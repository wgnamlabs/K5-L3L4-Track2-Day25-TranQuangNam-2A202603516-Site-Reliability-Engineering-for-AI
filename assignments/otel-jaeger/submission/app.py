import asyncio
import os
import random

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from opentelemetry import propagate, trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import SpanKind, Status, StatusCode

provider = TracerProvider()
provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
trace.set_tracer_provider(provider)
tracer = trace.get_tracer(__name__)
app = FastAPI()
FastAPIInstrumentor.instrument_app(app, excluded_urls="health")

class Chat(BaseModel):
    query: str
    fault: str | None = None

@app.get('/health')
async def health():
    return {'ok': True}

@app.post('/weather')
async def weather(body: dict):
    if body.get('fault') == 'tool_error':
        raise HTTPException(500, 'Tool unavailable')
    if body.get('fault') == 'tool_timeout':
        await asyncio.sleep(2)
    return {'temperature': '28C', 'condition': 'sunny'}

async def call_tool(fault):
    url = os.environ.get('TOOL_URL', 'http://weather-tool:8000/weather')
    async with httpx.AsyncClient(timeout=0.6) as client:
        for attempt in range(3):
            if attempt:
                await asyncio.sleep(random.uniform(0, min(0.25, 0.05 * 2 ** (attempt - 1))))
            with tracer.start_as_current_span('POST weather', kind=SpanKind.CLIENT) as span:
                span.set_attribute('http.request.method', 'POST')
                span.set_attribute('url.full', url)
                if attempt:
                    span.set_attribute('http.request.resend_count', attempt)
                headers = {}
                propagate.inject(headers)
                try:
                    response = await client.post(url, json={'fault': fault}, headers=headers)
                    span.set_attribute('http.response.status_code', response.status_code)
                    if response.status_code >= 500:
                        span.set_status(Status(StatusCode.ERROR))
                        if attempt < 2:
                            continue
                        raise HTTPException(503, 'Tool unavailable')
                    response.raise_for_status()
                    return response.json()
                except httpx.TimeoutException as exc:
                    span.record_exception(exc)
                    span.set_status(Status(StatusCode.ERROR))
                    raise HTTPException(504, 'Tool timeout') from exc

@app.post('/chat')
async def chat(body: Chat):
    weather_data = await call_tool(body.fault)
    try:
        with tracer.start_as_current_span('chat mock-model') as span:
            span.set_attribute('gen_ai.operation.name', 'chat')
            span.set_attribute('gen_ai.provider.name', 'mock')
            span.set_attribute('gen_ai.request.model', 'mock-model')
            span.set_attribute('gen_ai.usage.input_tokens', max(1, len(body.query) // 4))
            span.set_attribute('gen_ai.usage.output_tokens', 12)
            if body.fault == 'llm_error':
                raise RuntimeError('Mock LLM unavailable')
            await asyncio.sleep(0.05)
            return {'response': 'Trời nắng, 28°C.', 'weather': weather_data}
    except RuntimeError as exc:
        raise HTTPException(502, 'LLM unavailable') from exc
