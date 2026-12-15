"""Traces da aplicação, exportados por OTLP/HTTP para o OpenTelemetry Collector.

O que vai para o trace é decidido aqui, numa configuração só (APP_ENV):
- production: só metadados (empresa, origem, tokens, documentos usados). Nenhum conteúdo.
- development: também a pergunta, as mensagens enviadas ao modelo e a resposta, para o suporte investigar.
CPF e salário são redigidos pelo Collector antes do Jaeger, em qualquer ambiente (otel/collector.yaml).
"""

import json

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from . import config


def setup() -> None:
    resource = Resource.create({"service.name": config.OTEL_SERVICE_NAME,
                                "deployment.environment.name": config.APP_ENV})
    provider = TracerProvider(resource=resource)
    exporter = OTLPSpanExporter(endpoint=f"{config.OTEL_EXPORTER_OTLP_ENDPOINT}/v1/traces")
    provider.add_span_processor(BatchSpanProcessor(exporter, schedule_delay_millis=1000))
    trace.set_tracer_provider(provider)


tracer = trace.get_tracer("assistant")


def set_content(span, key: str, value) -> None:
    """Grava conteúdo no span só quando o ambiente permite. Listas e dicionários viram JSON."""
    if not config.CAPTURE_CONTENT:
        return
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False)
    span.set_attribute(key, value)
