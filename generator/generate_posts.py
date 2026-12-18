#!/usr/bin/env python3
"""
AI-Powered Blog Post Generator for DevTech Insights
Generates high-quality English tech blog posts using the Agnes API.
Designed to run as a GitHub Actions scheduled job.

Usage:
    python generate_posts.py                    # Generate 1 post (default)
    python generate_posts.py --count 3          # Generate 3 posts
    python generate_posts --dry-run             # Print without saving
"""

import os
import re
import sys
import json
import argparse
import hashlib
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

# ============================================================
# Configuration
# ============================================================

# API config - read from environment variables (GitHub Secrets)
# Now backed by Agnes (https://api.agnes-ai.cn). The GitHub Secret is named
# AGNES_API_KEY (value = the Agnes API key).
AGNES_API_KEY = os.environ.get("AGNES_API_KEY", "")
AGNES_API_URL = "https://api.agnes-ai.cn/v1/chat/completions"
# 2026-12-18: agnes-2.0-flash 服务端 500 get_channel_failed
# 定价页确认当前唯一免费文本模型为 agnes-3.0-flash（输入/输出均 ¥0，default 用户）
# AGNES_MODEL 是 env 覆盖的基线；CURRENT_MODEL 是运行时生效模型，可被每日检查升级并持久化
AGNES_MODEL = os.environ.get("AGNES_MODEL", "agnes-3.0-flash")
CURRENT_MODEL = AGNES_MODEL

# Cover image (v1): Unsplash official API. Falls back to Picsum if no key / API fails.
UNSPLASH_ACCESS_KEY = os.environ.get("UNSPLASH_ACCESS_KEY", "")
UNSPLASH_API_URL = "https://api.unsplash.com/photos/random"
# Topic-agnostic, no-key fallback cover (deterministic per slug)
PICSUM_FALLBACK = lambda slug: f"https://picsum.photos/seed/{slug}/1200/630.webp"

# Blog config
BLOG_ROOT = Path(__file__).resolve().parent.parent
POSTS_DIR = BLOG_ROOT / "source" / "_posts"

# Post history tracker - avoids duplicate topics
HISTORY_FILE = BLOG_ROOT / "generator" / ".topic_history.json"

# ============================================================
# Free model discovery (2026-12-18, revised 2026-12-18)
# 每天最多检查一次 Agnes 定价页：若有比当前更新的免费文本模型，
# 先用真实请求测试接口可用，再切换并持久化到 .model_state.json。
# 不再在 500 时实时切换（500 时服务端已失效，实时查询无意义）。
# 抓取失败一律回退内置清单，绝不因查模型而中断写稿。
# ============================================================
PRICING_URL = "https://www.agnes-ai.cn/zh-Hans/docs/pricing.md"
MODEL_CACHE_FILE = BLOG_ROOT / "generator" / ".free_models.json"
MODEL_STATE_FILE = BLOG_ROOT / "generator" / ".model_state.json"
MODEL_CACHE_TTL = 7 * 24 * 3600  # seconds (stale cache fallback only)
DEFAULT_FREE_MODELS = ["agnes-3.0-flash"]  # 2026-12-18 定价页核实的免费文本模型

# 话题自动扩充用：seed × angle 组合生成，纯离线、不依赖 API
EXPANSION_SEEDS = [
    "Spring Boot 4", "Java 25", "Virtual Threads", "GraalVM Native Image",
    "Spring AI", "LangChain4j", "RAG Pipeline", "Vector Database",
    "Kafka Streams", "gRPC", "R2DBC", "Kubernetes Operator", "Terraform",
    "Redis Caching", "PostgreSQL Tuning", "Elasticsearch", "OpenTelemetry",
    "Resilience4j", "JVM Tuning", "Spring Security", "OAuth2", "MapStruct",
    "JUnit 6", "Testcontainers", "Docker Multi-stage Build", "GitHub Actions CI",
    "Observability", "Circuit Breaker", "Event Sourcing", "CQRS",
    "Rate Limiting", "Distributed Tracing", "Zero Trust", "Secrets Management",
]
EXPANSION_ANGLES = [
    "A Practical Guide", "Production Checklist", "Common Pitfalls",
    "Performance Tuning", "Best Practices", "Migration Guide",
    "For Backend Engineers", "With Code Examples", "Architecture Patterns",
]
LOW_TOPIC_THRESHOLD = 10  # 库存低于此值自动扩充

# ============================================================
# SEO-Optimized Topic Bank
# ============================================================

TOPICS = [
    # ============================================================
    # [NEW] 高优先级新鲜选题（2025-2026）—— 置于列表最前，优先被生成器采用
    # ============================================================

    # === [NEW] AI Agents & LLMOps (2025-2026) ===
    "Agentic RAG: Combining Retrieval with Autonomous Agents",
    "Building Multi-Agent Systems with LangGraph and Java",
    "LLM Observability: Tracing, Evaluations, and Langfuse Deep Dive",
    "Prompt Caching Strategies: Reducing Token Cost and Latency",
    "Building Reliable Tool Calling for LLM Agents",
    "LLM Routing and Model Selection: Smart Gateways for Cost and Quality",
    "Regression Testing for LLM Outputs: Catching Quality Drift",
    "Content Moderation and Safety Filters for LLM Apps",
    "Small Language Models (SLMs): When to Use Phi, Gemma, and MiniCPM",
    "Distilling and Quantizing LLMs for Edge and On-Prem Deployment",
    "Hybrid Search: Combining Vector and Keyword Retrieval for RAG",
    "GraphRAG: Using Knowledge Graphs to Improve LLM Answers",
    "Hands-On: Building MCP Servers and Clients in Java",
    "Prompt Versioning and A/B Testing for LLM Features",
    "LLMOps: CI/CD, Evaluation, and Monitoring for AI Applications",
    "PII Detection and Redaction in LLM-Powered Applications",
    "Structured Output and JSON Mode for Reliable LLM Integrations",
    "Agent Memory Architectures: Short-Term, Long-Term, and Episodic",
    "Tool-Use Frameworks for Java: From Function Calling to Agents",
    "RAG Evaluation Metrics: Faithfulness, Relevance, and Hallucination",
    "Building a Coding Assistant Backend with Java and LLMs",

    # === [NEW] Java 24/25 & Spring 6/7 / Native Images ===
    "What's New in Java 24: Stream Gatherers, Scoped Values, and More",
    "Java 25 Preview: Features Backend Developers Should Watch",
    "Spring Boot 4 and Spring Framework 7: What's Changing in 2026",
    "Building Native Images with Spring Boot and GraalVM",
    "CRaC: Cutting Spring Boot Startup Time with Coordinated Restore at Checkpoint",
    "Migrating Blocking Code to Virtual Threads: A Step-by-Step Guide",
    "R2DBC and Reactive Relational Access in Spring Boot",
    "Spring Authorization Server: OAuth2 and OIDC from Scratch",
    "Spring Cloud 2025: Service Discovery, Config, and Resilience",
    "MapStruct vs Manual Mappers: Reducing Boilerplate in Java DTOs",
    "jOOQ vs Hibernate: When to Use SQL-First Data Access",
    "Quarkus vs Spring Boot: Choosing a Java Framework in 2026",
    "Java Flight Recorder (JFR): Production Diagnostics Without Overhead",
    "Spring AOT and Native Image: Solving Reflection and Proxy Pitfalls",
    "Building gRPC Services with Java and Spring Boot",
    "Spring Batch for Large-Scale Data Processing Pipelines",
    "Spring Integration: Enterprise Integration Patterns in Practice",
    "Helidon and Micronaut: Lightweight Alternatives to Spring Boot",

    # === Java & Spring Boot ===
    "How to Build a REST API with Spring Boot 3 and Java 21",
    "Spring Boot 3 Virtual Threads: A Practical Performance Guide",
    "Record Patterns in Java 21: Write Cleaner Data-Centric Code",
    "Building Reactive Microservices with Spring WebFlux",
    "Spring Boot 3 Observability with Micrometer and OpenTelemetry",
    "Spring Security 6: JWT Authentication from Scratch",
    "Spring Boot Testing: Unit Tests, Integration Tests, and Testcontainers",
    "Java 21 Pattern Matching for Switch: Real-World Examples",
    "Building a CRUD Application with Spring Boot and JPA",
    "Spring Boot Graceful Shutdown: Why and How",
    "Java Functional Programming: Streams, Optional, and Collectors",
    "Spring Boot Actuator: Production-Ready Monitoring",
    "Handling Transactions in Spring: @Transactional Deep Dive",
    "Java Multithreading Best Practices in 2026",
    "Building REST Clients with Spring 6 RestClient",
    "Spring Boot 3.2+ Features Every Developer Should Know",
    "Migrating from Spring Boot 2.x to 3.x: A Complete Checklist",
    "Building GraphQL APIs with Spring for GraphQL",
    "Spring Modulith: Building Modular Monoliths the Right Way",
    "Java 21 Sequenced Collections: Practical Use Cases",
    "Structured Concurrency in Java 21: Virtual Threads in Action",
    "Building Custom Spring Boot Starters: When and How",
    "Handling File Uploads in Spring Boot with MultipartFile",
    "Spring Scheduled Tasks: @Scheduled and @Async Patterns",
    "Building WebSocket Applications with Spring Boot",
    "Java Records as DTOs: Best Practices",
    "Spring Boot Profiles: Environment-Specific Configuration",
    "Bulkhead Pattern in Java: Resilience4j in Action",
    "Spring Boot + Elasticsearch: Full-Text Search Integration",
    "Spring for Apache Kafka: Producer and Consumer Patterns",

    # === AI & LLM Integration ===
    "Building an AI-Powered Chatbot with Spring Boot and LangChain4j",
    "Practical Guide to RAG: Enhancing LLM Responses with Your Own Data",
    "How to Build a Multi-Model AI Gateway with Spring Cloud Gateway",
    "Semantic Search with Vector Databases: A Developer's Guide",
    "Fine-Tuning vs RAG: Choosing the Right Approach for Your AI App",
    "Building AI Agents with Spring AI Framework",
    "Deploying LLMs in Production: A Backend Engineer's Guide",
    "Integrating OpenAI API with Spring Boot: Complete Tutorial",
    "Prompt Engineering for Developers: Patterns and Anti-Patterns",
    "Building a Code Review Assistant with LLMs and Java",
    "Vector Database Comparison: Pinecone vs Weaviate vs Qdrant",
    "Cost Optimization Strategies for LLM API Usage",
    "Building Intelligent Document Processing Pipelines with AI",
    "Building a RAG Pipeline with pgvector and Spring Boot",
    "LLM Function Calling: A Practical Guide for Backend Devs",
    "Streaming LLM Responses with Server-Sent Events in Java",
    "Building a Local RAG System with Ollama and LangChain4j",
    "Evaluating RAG Systems: Metrics and Methods",
    "AI Gateway Rate Limiting and Cost Control",
    "Building an LLM-Powered Slack Bot with Java",
    "Multimodal LLMs: Processing Images and Documents in Java",
    "Embeddings Explained: From Theory to pgvector Practice",
    "Guardrails for LLM Applications: Input and Output Validation",
    "Building a Semantic Cache for LLM Calls with Redis",
    "Model Context Protocol (MCP): What Backend Devs Need to Know",
    "Self-Hosting Open-Source LLMs: Cost-Benefit Analysis",

    # === System Design & Architecture ===
    "Microservices vs Modular Monolith: Making the Right Choice in 2026",
    "Event-Driven Architecture with Kafka and Spring Boot",
    "Designing Resilient Systems: Circuit Breaker and Retry Patterns",
    "API Gateway Patterns: Rate Limiting, Caching, and Authentication",
    "Database Sharding 101: When and How to Scale Horizontally",
    "CQRS and Event Sourcing: A Practical Introduction",
    "Designing RESTful APIs: Best Practices and Common Pitfalls",
    "CAP Theorem Explained: Consistency, Availability, Partition Tolerance",
    "Building Scalable Notification Systems: Architecture Deep Dive",
    "Backend System Design Interview: Design a URL Shortener",
    "Designing Idempotent APIs for Reliable Distributed Systems",
    "Distributed Caching with Redis: Patterns and Anti-Patterns",
    "Designing Rate Limiting Systems: Token Bucket vs Sliding Window",
    "Saga Pattern for Distributed Transactions in Microservices",
    "Backend for Frontend (BFF) Pattern: When to Use It",
    "Designing a Multi-Tenant SaaS Architecture",
    "Strangler Fig Pattern: Migrating Monolith to Microservices",
    "Choosing Between SQL and NoSQL: A Decision Framework",
    "Designing Idempotency Keys for Safe Retries",
    "Designing a Real-Time Chat System: Architecture Deep Dive",
    "Outbox Pattern: Reliable Event Publishing from Databases",
    "Leader Election in Distributed Systems: Algorithms and Trade-offs",

    # === DevOps & Cloud ===
    "GitHub Actions CI/CD Pipeline for Spring Boot Microservices",
    "Containerizing Spring Boot Applications: From Docker to Kubernetes",
    "Monitoring Java Applications with Prometheus and Grafana",
    "Terraform vs Pulumi: Infrastructure as Code for Java Teams",
    "Zero-Downtime Deployments for Spring Boot Applications",
    "Kubernetes for Java Developers: A Practical Guide",
    "Docker Compose for Local Spring Boot Development",
    "Helm Charts for Spring Boot: Package and Deploy to Kubernetes",
    "Git Workflows for Teams: GitFlow vs Trunk-Based Development",
    "Cloud Cost Optimization for Java Microservices",
    "Building a Multi-Environment CI/CD Pipeline with GitHub Actions",
    "Service Mesh with Istio: When Do You Need It?",
    "Blue-Green vs Canary Deployments: A Practical Comparison",
    "GitHub Actions Caching: Speed Up Your CI Pipeline",
    "Infrastructure as Code with OpenTofu",
    "Observability 101: Logs, Metrics, and Traces",
    "Building a GitOps Workflow with ArgoCD",
    "AWS Lambda for Java: Cold Starts and Optimization",
    "Container Security Best Practices for Spring Boot",
    "Multi-Region Deployment Strategies for Java Apps",
    "Observability with OpenTelemetry and Tempo",
    "Chaos Engineering for Java Microservices",

    # === Performance & Optimization ===
    "JVM Performance Tuning: Garbage Collection Strategies in 2026",
    "Optimizing Database Queries in Spring Boot with Hibernate 6",
    "Caching Strategies for High-Performance Java Applications",
    "Profiling Spring Boot Applications with Async Profiler",
    "Reducing Docker Image Size for Spring Boot: From 500MB to 100MB",
    "Connection Pool Tuning: HikariCP Best Practices",
    "Optimizing JPA Performance: N+1 Queries, Fetch Strategies, and Batching",
    "Java Memory Leaks: Detection and Prevention",
    "Spring Boot Performance Benchmark: WebFlux vs MVC vs Virtual Threads",
    "Indexing Strategies for MySQL and PostgreSQL",
    "Load Testing Spring Boot Applications with k6 and Gatling",
    "Spring Boot Startup Time Optimization: A Practical Guide",
    "Off-Heap Memory in Java: When and How",
    "Benchmarking JVM Garbage Collectors: G1 vs ZGC vs Shenandoah",
    "Database Connection Pool Sizing: A Formula That Works",
    "HTTP/2 and HTTP/3 for Java Backends",
    "Async Logging with Log4j2 and AsyncAppender",
    "Profiling Memory with Eclipse MAT",
    "Reducing P99 Latency in Spring Boot Services",
    "JVM Tuning for Containerized Workloads",

    # === Databases & Data ===
    "MySQL vs PostgreSQL for Java Applications in 2026",
    "Spring Data JPA vs MyBatis: Which One Should You Choose?",
    "Database Migration with Flyway: Version Control for Your Schema",
    "Redis for Caching in Spring Boot: A Complete Guide",
    "Working with MongoDB in Spring Boot: A Developer's Guide",
    "Elasticsearch for Full-Text Search in Java Applications",
    "Database Replication: Master-Slave vs Multi-Master",
    "Introduction to Apache Kafka for Java Developers",
    "PostgreSQL Index Types: B-Tree, GIN, BRIN Explained",
    "Change Data Capture with Debezium and Kafka",
    "Time-Series Data with PostgreSQL and TimescaleDB",
    "Database Deadlocks: Causes, Detection, and Prevention",
    "JSONB in PostgreSQL: When to Use Document Storage",
    "Partitioning Large Tables in MySQL and PostgreSQL",
    "Database Backup Strategies: PITR and Beyond",
    "Database Connection Pooling with HikariCP Internals",

    # === Career & Best Practices ===
    "Clean Code in Java: Principles Every Developer Should Know",
    "Effective Code Review: A Guide for Backend Engineers",
    "Logging Best Practices for Spring Boot Applications",
    "Exception Handling Patterns in Java: Checked vs Unchecked",
    "API Versioning Strategies for RESTful Services",
    "Secrets Management for Java Applications: Vault, AWS Secrets Manager",
    "Building Developer Documentation with AsciiDoc and Spring REST Docs",
    "Contract Testing with Spring Cloud Contract: A Practical Guide",
    "Why Your Spring Boot Application Is Slow: A Debugging Checklist",
    "Writing Effective Technical Documentation",
    "Refactoring Legacy Java Code: A Safe Approach",
    "TDD in Practice: When Test-First Pays Off",
    "SOLID Principles in Java: Real Examples",
    "How to Onboard onto a Large Java Codebase",
    "Technical Debt: Managing the Hidden Cost",
    "Pair Programming in Remote Teams",
    "The 12-Factor App Methodology for Java Developers",

    # === Security ===
    "Spring Security 6 Authorization: Method and URL Security",
    "OAuth2 and OIDC for Spring Boot: A Practical Setup",
    "Preventing SQL Injection in Java Applications",
    "CSRF Protection in Spring Boot Applications",
    "Secure Secret Storage with HashiCorp Vault",
    "JWT Best Practices: Avoid These Common Mistakes",
    "Implementing Rate Limiting to Prevent API Abuse",
    "OWASP Top 10 for Java Developers",
    "Encrypting Sensitive Data in Spring Boot with Jasypt",
    "Spring Security with Keycloak: SSO Integration",
    "Content Security Policy for Web Applications",
    "Hardening Your Spring Boot Application for Production",

    # === Testing & Quality Assurance ===
    "Property-Based Testing in Java with jqwik",
    "Contract Testing Microservices with Pact",
    "Integration Testing with Testcontainers and PostgreSQL",
    "Mocking Best Practices in Unit Tests",
    "Mutation Testing with PIT: Find Weak Tests",
    "Performance Testing Spring Boot with JMeter",
    "End-to-End Testing Strategies for Microservices",
    "Snapshot Testing for API Responses",
    "The Test Pyramid: Balancing Unit, Integration, E2E",
    "Flaky Tests: Detection and Elimination",

    # === Messaging & Streaming ===
    "Apache Kafka vs RabbitMQ: Choosing the Right Broker",
    "Kafka Consumer Groups: Rebalancing and Lag",
    "Building Event-Driven Microservices with RabbitMQ",
    "Exactly-Once Semantics in Kafka: Myth or Reality",
    "Dead Letter Queues: Handling Failed Messages",
    "Kafka Streams for Real-Time Aggregation",
    "Apache Pulsar vs Kafka: A Comparison",
    "Event Sourcing with Axon Framework",

    # === Cloud Native & Kubernetes ===
    "Kubernetes Operators for Java Apps: When You Need One",
    "Horizontal Pod Autoscaling for Spring Boot",
    "Kubernetes ConfigMaps and Secrets Best Practices",
    "Debugging Java Applications in Kubernetes",
    "Service Mesh Comparison: Istio vs Linkerd vs Consul",
    "Kubernetes Networking for Backend Devs",
    "StatefulSets for Stateful Java Workloads",
    "Cost-Effective Kubernetes for Side Projects",

    # ============================================================
    # [NEW] 补充选题 —— 追加于列表末尾，进一步拉长资源池跑道
    # ============================================================

    # === [NEW] System Design Deep-Dives (Interview-Style) ===
    "System Design Interview: Design a Rate Limiter",
    "System Design Interview: Design a Distributed Message Queue",
    "System Design Interview: Design a Notification Service",
    "System Design Interview: Design a Search Autocomplete",
    "System Design Interview: Design a Payment System",
    "System Design Interview: Design a Collaborative Real-Time Editor",
    "System Design Interview: Design a Metrics and Monitoring Platform",
    "Consistent Hashing Explained: Scaling Distributed Caches",
    "Raft and Paxos: Understanding Distributed Consensus",
    "Distributed Locks: Redlock, ZooKeeper, and Etcd Patterns",
    "Bloom Filters and Count-Min Sketch in Large-Scale Systems",
    "Event Sourcing in Practice: Lessons and Pitfalls",
    "Designing a Distributed Rate Limiter with Redis and Lua",
    "Caching Strategies: Cache-Aside, Write-Through, and Write-Behind",

    # === [NEW] Data Engineering & Modern Databases ===
    "CockroachDB and TiDB: Distributed SQL for Java Apps",
    "ClickHouse for Analytics: A Java Developer's Introduction",
    "Neo4j and Graph Databases: When Relationships Matter",
    "Amazon DynamoDB Data Modeling for Java Backends",
    "ScyllaDB and Cassandra: Wide-Column at Scale",
    "Change Data Capture Patterns with Debezium Deep Dive",
    "Materialized Views and Incremental Computation in Postgres",
    "Database Sharding with Vitess: Scaling MySQL Horizontally",
    "Vector Index Tuning: HNSW vs IVF in pgvector and Beyond",

    # === [NEW] Observability, SRE & FinOps ===
    "SLOs, SLIs, and Error Budgets: A Practical SRE Guide",
    "OpenTelemetry Collector: Pipelines and Best Practices",
    "Distributed Tracing in Practice: From Spans to Insights",
    "Incident Response and Postmortems for Backend Teams",
    "FinOps for Engineering: Cutting Cloud Spend Without Breaking Things",
    "Karpenter and Cluster Autoscaling for Kubernetes Cost Savings",
    "eBPF for Java Developers: Observability Beyond the JVM",
    "Chaos Engineering with Litmus and Chaos Mesh",
    "On-Call Rotations and Alerting That Doesn't Burn People Out",
    "Progressive Delivery with Argo Rollouts and Flagger",

    # === [NEW] Security: Zero Trust & API Security ===
    "OWASP API Security Top 10: Protecting Your Endpoints",
    "Zero Trust Architecture for Microservices",
    "mTLS and SPIFFE/SPIRE: Securing Service-to-Service Traffic",
    "Secrets Rotation and Management in Spring Boot",
    "Threat Modeling for Backend Applications",
    "Software Supply Chain Security: SBOM, Signing, and Provenance",
    "Fuzzing Java Applications to Find Hidden Bugs",
    "Rate Limiting and WAF Strategies to Stop API Abuse",

    # === [NEW] Advanced Testing & Quality ===
    "API Testing with REST Assured and Testcontainers",
    "Chaos Testing Microservices: Breaking Things on Purpose",
    "Test Data Management for Reliable CI Pipelines",
    "Visual and Snapshot Testing for API Contracts",
    "Load and Performance Testing with k6: A Java Backend Guide",
    "Managing Flaky Tests: A Strategy for Stable CI",
    "Contract Testing with Spring Cloud Contract in Depth",
    "Property-Based Testing Patterns for Robust Java Code",

    # === [NEW] Streaming & Messaging Deep-Dives ===
    "Apache Kafka Deep Dive: Tiered Storage and Consumer Lag",
    "NATS vs Kafka vs Pulsar: Choosing Your Messaging Backbone",
    "Amazon SQS and SNS for Java: Building Resilient Pipelines",
    "Redpanda: A Kafka-Compatible Engine Without ZooKeeper",
    "Kafka Transactions and Exactly-Once Processing in Practice",
    "RabbitMQ Quorum Queues: Durable Messaging Done Right",
    "Google Pub/Sub and Azure Service Bus for Java Backends",
    "Dead Letter Queues and Poison Pill Handling in Production",

    # === [NEW] Cloud Native & Edge ===
    "Dapr: Building Portable Microservices with Building Blocks",
    "KEDA: Event-Driven Autoscaling for Kubernetes",
    "Knative and Serverless Java: Scale-to-Zero in Practice",
    "WebAssembly (WASM) in the Cloud Native Stack",
    "Building Edge Services with Java and GraalVM Native Image",
    "Vertical Pod Autoscaling and Right-Sizing Java Workloads",
    "Service Mesh in Production: Traffic Management and mTLS",

    # === [NEW] Engineering Leadership & Career ===
    "From Senior to Staff Engineer: What Actually Changes",
    "Writing Effective Design Docs and RFCs",
    "Tech Lead Survival Guide: Balancing Code and People",
    "Mentoring Junior Developers: A Practical Framework",
    "Running Effective Technical Interviews for Backend Roles",
    "Managing Technical Debt Without Killing Velocity",
    "The RFC Process: How to Drive Decisions Across Teams",
    "On-Call and Reliability Culture: Lessons from Mature Orgs",
]

# ============================================================
# Helper Functions
# ============================================================

def slugify(title):
    """Convert a title to a URL-friendly slug."""
    slug = title.lower()
    slug = re.sub(r'[^\w\s-]', '', slug)
    slug = re.sub(r'[-\s]+', '-', slug).strip('-')
    return slug


def _parse_free_models(md_text):
    """Parse free text models from the pricing Markdown table.

    A model is free when its row in the text-model table shows ¥0 (either
    as a price or as the literal '免费') in the 天使用户体验价 column.
    """
    # Only look at the 文本模型 section, stop at the next top-level heading
    m = re.search(r"## 文本模型(.*?)(?=\n## |\Z)", md_text, re.S)
    section = m.group(1) if m else md_text

    found = []
    # Each model starts at a rowSpan cell containing `model-id`
    starts = list(re.finditer(r'rowSpan="\d+">`(agnes-[\w.\-]+)`', section))
    for i, sm in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(section)
        block = section[sm.start():end]
        model = sm.group(1)
        # Free = ¥0 or 免费 appears in this model's price block
        if re.search(r"¥0\s*/\s*M|免费|`¥0`", block) and model not in found:
            found.append(model)
    return found


def get_free_models(force_refresh=False):
    """Fetch latest free text models from Agnes pricing page.

    Order: fresh HTTP fetch -> local cache (7d TTL) -> built-in defaults.
    Never raises: model discovery must not block post generation.
    """
    now = time.time()

    # Serve cache if still fresh and no refresh requested
    if not force_refresh and MODEL_CACHE_FILE.exists():
        try:
            cached = json.loads(MODEL_CACHE_FILE.read_text(encoding="utf-8"))
            if now - cached.get("fetched_at", 0) < MODEL_CACHE_TTL and cached.get("models"):
                return cached["models"]
        except Exception as e:
            print(f"[WARN] Read model cache failed: {e}")

    # Live fetch
    try:
        resp = requests.get(PRICING_URL, timeout=20)
        resp.raise_for_status()
        models = _parse_free_models(resp.text)
        if models:
            MODEL_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            MODEL_CACHE_FILE.write_text(
                json.dumps({"fetched_at": now, "models": models}, ensure_ascii=False, indent=2),
                encoding="utf-8")
            print(f"[OK] Free text models from pricing: {models}")
            return models
        print("[WARN] No free text model parsed from pricing page")
    except Exception as e:
        print(f"[WARN] Fetch pricing page failed: {e}")

    # Stale cache fallback
    if MODEL_CACHE_FILE.exists():
        try:
            cached = json.loads(MODEL_CACHE_FILE.read_text(encoding="utf-8"))
            if cached.get("models"):
                print(f"[INFO] Using cached free models: {cached['models']}")
                return cached["models"]
        except Exception:
            pass

    print(f"[INFO] Using built-in free models: {DEFAULT_FREE_MODELS}")
    return list(DEFAULT_FREE_MODELS)


def _model_version(model):
    """Extract comparable version tuple from a model id.

    agnes-3.0-flash -> (3, 0); agnes-2.5-pro -> (2, 5); no number -> (0, 0).
    Only the numeric part is compared; flash/pro suffix is ignored.
    """
    m = re.search(r"(\d+)\.(\d+)", model)
    if m:
        return (int(m.group(1)), int(m.group(2)))
    m = re.search(r"(\d+)", model)
    return (int(m.group(1)), 0) if m else (0, 0)


def load_model_state():
    """Load persisted model state (current model + last daily check date)."""
    if MODEL_STATE_FILE.exists():
        try:
            return json.loads(MODEL_STATE_FILE.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"[WARN] Read model state failed: {e}")
    return {}


def save_model_state(state):
    """Persist model state so upgrades survive across daily runs."""
    try:
        MODEL_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        MODEL_STATE_FILE.write_text(
            json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        print(f"[WARN] Save model state failed: {e}")


def test_model(model, api_key, timeout=30):
    """Verify a model endpoint with a minimal real request before switching."""
    try:
        resp = requests.post(
            AGNES_API_URL,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={"model": model, "messages": [{"role": "user", "content": "Reply with OK"}],
                  "max_tokens": 10},
            timeout=timeout
        )
        if resp.status_code == 200:
            data = resp.json()
            content = data.get("choices", [{}])[0].get("message", {}).get("content", "")
            if content:
                print(f"[OK] Model {model} passed live test")
                return True
        print(f"[WARN] Model {model} test HTTP {resp.status_code}: {resp.text[:150]}")
    except Exception as e:
        print(f"[WARN] Model {model} test error: {e}")
    return False


def check_and_upgrade_model(api_key, skip_check=False):
    """Daily model check: switch to a newer free model only after a live test passes.

    - Runs at most once per calendar day (last_check_date in state file).
    - Restores a previously persisted upgrade on every run.
    - Fetches the freshest free-model list; only models with a higher version
      than the current one are candidates, newest first.
    - Each candidate must pass a real API test before it becomes current.
    - Never raises; any failure keeps the current model and writing continues.
    - skip_check=True restores the persisted model but does no network or disk
      writes (used by --dry-run).
    """
    global CURRENT_MODEL
    state = load_model_state()

    # Restore a persisted upgrade from a previous run
    persisted = state.get("current_model")
    if persisted:
        CURRENT_MODEL = persisted

    if skip_check:
        print(f"[INFO] Dry-run: model check skipped, using {CURRENT_MODEL}")
        return CURRENT_MODEL

    today = datetime.now().strftime("%Y-%m-%d")
    if state.get("last_check_date") == today:
        print(f"[INFO] Model check already done today ({today}), using {CURRENT_MODEL}")
        return CURRENT_MODEL

    print(f"[INFO] Daily model check: current={CURRENT_MODEL} (ver {_model_version(CURRENT_MODEL)})")
    free = get_free_models(force_refresh=True)
    cur_ver = _model_version(CURRENT_MODEL)
    newer = [m for m in free if _model_version(m) > cur_ver]
    newer.sort(key=_model_version, reverse=True)

    if not newer:
        print(f"[INFO] No newer free model than {CURRENT_MODEL}")
    for m in newer:
        print(f"[INFO] Testing newer free model: {m}")
        if test_model(m, api_key):
            print(f"[OK] Model upgraded: {CURRENT_MODEL} -> {m}")
            CURRENT_MODEL = m
            break
        print(f"[WARN] Model {m} failed live test, skipping")

    state["current_model"] = CURRENT_MODEL
    state["last_check_date"] = today
    save_model_state(state)
    return CURRENT_MODEL


def load_topic_history():
    """Load previously used topics to avoid duplicates."""
    if HISTORY_FILE.exists():
        with open(HISTORY_FILE) as f:
            return json.load(f)
    return {"used_topics": [], "post_dates": []}


def save_topic_history(history):
    """Save updated topic history."""
    HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(HISTORY_FILE, 'w') as f:
        json.dump(history, f, indent=2)


def get_next_topic(history):
    """Pick an unused topic. Auto-expand supply when running low.

    NOTE: does NOT mark the topic as used. main() marks it only after the
    post is successfully saved, so a failed API call never burns a topic.
    """
    used_set = set(history["used_topics"])
    available = [t for t in TOPICS if t not in used_set]

    # Auto-expand when supply runs low. Expansion is deterministic
    # (seed x angle), so cross-run dedup via used_topics still works.
    if len(available) < LOW_TOPIC_THRESHOLD:
        existing = set(TOPICS)
        added = 0
        for seed in EXPANSION_SEEDS:
            for angle in EXPANSION_ANGLES:
                candidate = f"{seed}: {angle}"
                if candidate not in existing:
                    TOPICS.append(candidate)
                    existing.add(candidate)
                    added += 1
        if added:
            print(f"[OK] Low topic supply ({len(available)}), auto-expanded by {added}")
        available = [t for t in TOPICS if t not in used_set]

    if not available:
        # Everything used - reset to start a fresh cycle
        history["used_topics"] = []
        available = TOPICS[:]

    topic = available[0]
    return topic, history


def call_agnes(topic, api_key, max_retries=3):
    """Generate a blog post using the Agnes API with retry logic."""
    system_prompt = """You are an expert technical writer for a software engineering blog. 
Write high-quality, SEO-optimized blog posts in English.

Requirements:
- Write a complete, in-depth blog post (1500-2500 words)
- Use markdown formatting with proper headings (##, ###)
- Include code examples where relevant (use ```java, ```bash, ```yaml blocks)
- Start with a compelling introduction that hooks the reader
- Include a "Key Takeaways" section at the end
- Use natural language that ranks well for technical SEO
- Write as a seasoned engineer sharing practical experience
- DO NOT include disclaimer or "AI-generated" notes
- DO NOT include a conclusion section - end with Key Takeaways
- Frontmatter must include: title, date, tags, categories
- Include a concise SEO meta description (120-160 characters) in the desc field

Return ONLY valid JSON with this structure:
{
  "title": "Post title",
  "desc": "SEO meta description (120-160 chars, no quotes with issues)",
  "tags": ["tag1", "tag2", "tag3"],
  "categories": ["Java"],
  "content": "Full markdown content"
}

IMPORTANT: The JSON must be strictly valid and parseable. Inside string values, escape newlines as \\n and double quotes as \\". Do not use literal line breaks inside JSON strings."""

    user_prompt = f"Write a detailed technical blog post about: {topic}"

    session = requests.Session()

    # Model is resolved once per day by check_and_upgrade_model() in main().
    # A 500 means the server/channel is down; there is no point querying for a
    # replacement inside the error path (the endpoint is failing). We simply
    # retry with backoff and let the daily check handle model upgrades.
    model = CURRENT_MODEL

    for attempt in range(1, max_retries + 1):
        print(f"[INFO] Using model {model} (attempt {attempt}/{max_retries})")
        try:
            resp = session.post(
                AGNES_API_URL,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json"
                },
                json={
                    "model": model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt}
                    ],
                    "temperature": 0.7,
                    "max_tokens": 8000
                },
                timeout=300
            )

            if resp.status_code == 429:
                wait = 2 ** attempt
                print(f"[WARN] Rate limited (attempt {attempt}/{max_retries}), waiting {wait}s...")
                time.sleep(wait)
                continue

            if resp.status_code >= 500:
                print(f"[WARN] Server error {resp.status_code} (attempt {attempt}/{max_retries}): {resp.text[:150]}")
                if attempt < max_retries:
                    time.sleep(2 ** attempt)
                continue

            resp.raise_for_status()
            data = resp.json()
            raw = data["choices"][0]["message"]["content"]

            # Extract JSON from response (handle markdown code block wrapping)
            result = extract_json(raw)
            if result:
                print(f"[OK] Post generated with model {model}")
                return result

            print(f"[WARN] Failed to parse JSON on attempt {attempt}/{max_retries}")

        except requests.exceptions.Timeout:
            print(f"[WARN] Timeout on attempt {attempt}/{max_retries}")
        except requests.exceptions.RequestException as e:
            print(f"[WARN] API request failed on attempt {attempt}/{max_retries}: {e}")

        if attempt < max_retries:
            wait = 2 ** attempt
            print(f"  Retrying in {wait}s...")
            time.sleep(wait)

    print(f"[ERROR] All {max_retries} attempts failed for topic: {topic}")
    return None


def extract_json(text):
    """Robustly extract JSON from API response text."""
    text = text.strip()

    # Try direct parse first
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Handle markdown code block wrapping
    # Remove ```json ... ``` or ``` ... ```
    lines = text.split('\n')
    if lines[0].strip().startswith('```'):
        lines = lines[1:]
    if lines and lines[-1].strip().startswith('```'):
        lines = lines[:-1]
    cleaned = '\n'.join(lines).strip()

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # Try to find JSON object boundaries
    start = text.find('{')
    end = text.rfind('}')
    if start != -1 and end != -1 and end > start:
        candidate = text[start:end+1]
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass

    # Last resort: try to repair common issues (unescaped newlines in strings)
    import re
    try:
        # Escape unescaped newlines within string values
        repaired = re.sub(r'(?<=[^\\])"(?:[^"\\]|\\.)*"', 
                         lambda m: m.group(0).replace('\n', '\\n').replace('\r', '\\r'), 
                         cleaned)
        return json.loads(repaired)
    except (json.JSONDecodeError, re.error):
        pass

    return None


def _build_unsplash_query(topic):
    """Strip filler words so Unsplash gets a cleaner search query."""
    stop = r"\b(a|an|the|for|with|in|on|of|to|and|vs|how|build|building|guide|"
    stop += r"practical|complete|introduction|deep dive|101|from scratch|"
    stop += r"a complete|real-world|developer's|developers)\b"
    q = re.sub(stop, " ", topic, flags=re.IGNORECASE)
    q = re.sub(r"\s+", " ", q).strip()
    return q or topic


def _to_webp(url):
    """Force WebP for cover images served by Imgix (Unsplash) / Picsum CDNs."""
    if "images.unsplash.com" in url:
        base = url.split("?")[0]
        return f"{base}?w=1200&q=80&fit=crop&fm=webp"
    if "picsum.photos" in url and not url.endswith(".webp"):
        return url + ".webp"
    return url


def fetch_cover_image(topic, slug, max_retries=3):
    """Fetch a topic-relevant cover image URL via Unsplash official API.

    - Requires UNSPLASH_ACCESS_KEY (set locally or as GitHub Secret).
    - On missing key, 401, 429 exhaustion, or any network error, falls back
      to Picsum (no key needed) so post generation never blocks.
    Returns a direct image URL string.
    """
    fallback = PICSUM_FALLBACK(slug)

    if not UNSPLASH_ACCESS_KEY:
        print("[INFO] UNSPLASH_ACCESS_KEY not set -> using Picsum fallback cover.")
        return fallback

    query = _build_unsplash_query(topic)
    session = requests.Session()

    for attempt in range(1, max_retries + 1):
        try:
            resp = session.get(
                UNSPLASH_API_URL,
                params={"query": query, "orientation": "landscape", "content_filter": "high"},
                headers={"Authorization": f"Client-ID {UNSPLASH_ACCESS_KEY}"},
                timeout=30,
            )
            if resp.status_code == 401:
                print("[WARN] Unsplash auth failed (401) -> Picsum fallback.")
                return fallback
            if resp.status_code == 429:
                wait = 2 ** attempt
                print(f"[WARN] Unsplash rate limited (attempt {attempt}/{max_retries}), wait {wait}s")
                import time
                time.sleep(wait)
                continue
            resp.raise_for_status()
            data = resp.json()
            url = (data.get("urls") or {}).get("regular")
            if url:
                webp_url = _to_webp(url)
                print(f"[OK] Cover via Unsplash: {webp_url[:78]}...")
                return webp_url
            return fallback
        except requests.exceptions.RequestException as e:
            print(f"[WARN] Unsplash request failed (attempt {attempt}/{max_retries}): {e}")
            if attempt < max_retries:
                import time
                time.sleep(2 ** attempt)

    print("[WARN] Unsplash unavailable after retries -> Picsum fallback.")
    return fallback


def save_post(post_data, topic, dry_run=False):
    """Save the generated post as a markdown file."""
    today = datetime.now(timezone.utc)
    date_str = today.strftime("%Y-%m-%d")
    slug = slugify(topic)
    filename = f"{date_str}-{slug}.md"
    filepath = POSTS_DIR / filename

    # Build frontmatter.
    # JSON double-quoted strings are valid YAML scalars AND escape the
    # characters that broke 7 legacy posts: ": " inside descriptions,
    # "@"-prefixed tags (@Transactional/@Scheduled), embedded quotes and
    # newlines. Always encode every scalar through yq() — never splice raw.
    def yq(value):
        return json.dumps(str(value), ensure_ascii=False)

    tags_str = ", ".join(yq(t) for t in post_data.get("tags", ["tech"]))
    cats_str = ", ".join(yq(c) for c in post_data.get("categories", ["Uncategorized"]))

    # Use AI-generated SEO description, fallback to title
    seo_desc = post_data.get("desc", "").strip() or post_data["title"]
    # Truncate at 160 chars for clean SERP snippets
    if len(seo_desc) > 160:
        seo_desc = seo_desc[:157].rstrip() + "..."

    # Fetch a topic-relevant cover image (Unsplash w/ Picsum fallback)
    cover_url = fetch_cover_image(topic, slug)

    frontmatter = f"""---
title: {yq(post_data['title'])}
date: {date_str}
tags: [{tags_str}]
categories: [{cats_str}]
cover: {yq(cover_url)}
description: {yq(seo_desc)}
---
"""

    full_content = frontmatter + "\n" + post_data["content"]

    if dry_run:
        print(f"[DRY-RUN] Would write: {filepath.name}")
        print(f"[DRY-RUN] Title: {post_data['title']}")
        print(f"[DRY-RUN] Size: {len(full_content)} chars")
        return filename

    POSTS_DIR.mkdir(parents=True, exist_ok=True)
    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(full_content)

    print(f"[OK] Saved: {filepath.name} ({len(full_content)} chars)")
    return filename


def generate_sitemap_index():
    """Generate a sitemap index for Google Search Console."""
    # We'll use the hexo-generator-sitemap plugin instead
    pass


# ============================================================
# Main
# ============================================================

def main():
    parser = argparse.ArgumentParser(description="Generate AI blog posts")
    parser.add_argument("--count", type=int, default=1, help="Number of posts to generate")
    parser.add_argument("--dry-run", action="store_true", help="Preview without saving")
    parser.add_argument("--topic", type=str, help="Specific topic to write about")
    args = parser.parse_args()

    if not AGNES_API_KEY:
        print("[ERROR] AGNES_API_KEY environment variable not set!")
        print("Set it locally or add it to GitHub Secrets as AGNES_API_KEY")
        sys.exit(1)

    print(f"=== DevTech Blog Post Generator ===")
    print(f"Posts to generate: {args.count}")
    print(f"Posts directory: {POSTS_DIR}")
    print()

    # Resolve the active model once per day. Newer free models are adopted only
    # after a live API test passes; failures here never block generation.
    check_and_upgrade_model(AGNES_API_KEY, skip_check=args.dry_run)
    print()

    history = load_topic_history()
    generated = []

    for i in range(args.count):
        print(f"\n--- Post {i+1}/{args.count} ---")

        if args.topic:
            topic = args.topic
        else:
            topic, history = get_next_topic(history)

        print(f"Topic: {topic}")
        print("Calling Agnes API...")

        post_data = call_agnes(topic, AGNES_API_KEY)
        if not post_data:
            print(f"[FAILED] Could not generate post for: {topic} - topic NOT consumed")
            continue

        filename = save_post(post_data, topic, dry_run=args.dry_run)
        generated.append(filename)

        # Consume the topic ONLY after the post is actually saved.
        # Failed API calls / parse errors leave the topic available for retry.
        if not args.dry_run:
            if topic not in history["used_topics"]:
                history["used_topics"].append(topic)

    # Only persist history if at least one post succeeded. This prevents a
    # fully-failed run from writing an unchanged (or newly reset) history file.
    if not args.dry_run and generated:
        save_topic_history(history)

    print(f"\n=== Done ===")
    print(f"Generated: {len(generated)} posts")
    for f in generated:
        print(f"  - {f}")
    print(f"\nNext step: Commit and push to trigger GitHub Pages deployment.")


if __name__ == "__main__":
    main()
