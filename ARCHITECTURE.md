# System Architecture

## Overview

Tomato AI Platform follows a modular, service-oriented architecture.

The platform separates real-time LLM request processing from
administrative operations and background workloads.

## High-Level Architecture

```mermaid
flowchart TD
    A[Product Teams] --> B[LLM Gateway]
    B --> C[Authentication]
    C --> D[Guardrails]
    D --> E[Budget and Rate Limits]
    E --> F[Semantic Cache]
    F -->|Cache Miss| G[Model Router]
    F -->|Cache Hit| H[Response]
    G --> I[OpenAI]
    G --> J[Groq]
    I --> H
    J --> H

    B --> K[Redis Queue]
    K --> L[Trace Worker]
    L --> M[(PostgreSQL)]

    N[Admin Dashboard] --> O[Control Plane]
    O --> M

    P[Refund Agent] --> B
    Q[Evaluation Runner] --> B
```

## Service Responsibilities

### Gateway — Data Plane

Handles real-time inference requests, authentication,
routing, caching, guardrails and provider communication.

### Control Plane

Manages teams, API keys, budgets, routing policies,
prompt versions and administrative operations.

### Trace Worker

Processes request metadata asynchronously and stores
observability information.

### Evaluation Runner

Executes evaluation datasets against different prompt
versions and models to compare accuracy, latency and cost.

### Refund Agent

Demonstrates an AI-powered customer support workflow
using function calling and a mock orders database.

## Infrastructure

| Component | Technology |
|-----------|------------|
| Application Framework | FastAPI |
| Primary Database | PostgreSQL |
| Vector Storage | pgvector |
| Cache | Redis |
| Message Queue | Redis Streams |
| Frontend | React and shadcn/ui |

## Design Principles

- Provider independence
- Tenant isolation
- Fault tolerance
- Cost transparency
- Asynchronous observability
- Security by design