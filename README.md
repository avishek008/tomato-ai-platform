# Tomato AI Platform

An internal AI infrastructure platform designed to provide
centralized access to multiple Large Language Model providers
through an OpenAI-compatible gateway.

## Problem Statement

Multiple engineering teams independently integrating LLM providers
can create operational challenges including:

- Unpredictable AI infrastructure costs
- Provider outages and service disruptions
- Sensitive customer information exposure
- Inconsistent prompt management
- Limited observability
- Lack of centralized usage governance

## Proposed Solution

Tomato AI Platform provides a centralized gateway that manages
LLM requests, provider selection, reliability, security,
cost control and observability.

## Planned Features

- OpenAI-compatible Chat Completions API
- Multi-provider LLM integration
- Intelligent model routing
- Automatic provider fallback
- Circuit breaker and retry mechanisms
- Semantic caching
- PII redaction
- Token and cost budgets
- API rate limiting
- Prompt version management
- Automated LLM evaluations
- Asynchronous request tracing
- Administrative dashboard
- AI-powered refund resolution agent

## Technology Stack

### Backend

- Python 3.12
- FastAPI
- SQLAlchemy
- PostgreSQL
- Redis
- pgvector

### Frontend

- React
- TypeScript
- Vite
- Tailwind CSS
- shadcn/ui

### LLM Providers

- OpenAI
- Groq

## Development Status

Day 1 — Project initialization and development environment setup.

## AI Usage Log

- ChatGPT assisted with initial architecture planning,
  technology selection, environment setup, project structure
  and documentation.