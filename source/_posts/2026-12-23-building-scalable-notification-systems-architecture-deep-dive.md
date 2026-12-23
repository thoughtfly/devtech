---
title: "Building Scalable Notification Systems: Architecture Deep Dive"
date: 2026-12-23
tags: ["Notification Systems", "Kafka", "Microservices", "Backend Architecture", "Kubernetes"]
categories: ["Java"]
cover: "https://images.unsplash.com/photo-1532102235608-dc8fc689c9ab?w=1200&q=80&fit=crop&fm=webp"
description: "Learn how to build a scalable notification system with Kafka, Redis, and microservices. Deep dive into architecture patterns, backpressure, and reliability."
---

## Introduction

Building a notification system sounds simple: user does X, send message Y. But at scale, it becomes a nightmare of duplicate deliveries, out-of-order messages, thundering herds, and channel-specific API rate limits. This post is a deep dive into the architecture patterns I've used to build notification systems handling millions of events per day.

## The Core Challenge

A notification system must handle:

- **Fan-out**: One event triggers N recipients
- **Multi-channel delivery**: Email, SMS, push, in-app
- **Idempotency**: Retries must not duplicate user-visible messages
- **Backpressure**: When a downstream channel is down, you cannot lose events, but you also cannot let the queue grow infinitely

## Architecture Overview

The architecture follows a classic event-driven pipeline:

1. **Ingestion Layer**: API gateway receives events, validates, writes to Kafka
2. **Processing Layer**: Consumers deduplicate, resolve fan-out, enrich events
3. **Channel Workers**: Specialized workers for each notification channel
4. **Delivery Log**: Immutable audit trail for every delivery attempt

### Why Kafka, Not RabbitMQ

Kafka's log-based storage gives us replayability. When a channel worker has a bug, we can reprocess from a specific offset. RabbitMQ's queue-based model discards messages after ack, making recovery much harder. For a system where we can afford 5 seconds of latency but not data loss, Kafka is the right tool.

## Event Schema Design

The event schema is the contract between all components. Keep it versioned:

```java
public class NotificationEvent {
    private String eventId;      // UUID, for idempotency
    private String tenantId;     // multi-tenant isolation
    private String type;         // e.g., "order.shipped"
    private String payload;      // JSON, channel-agnostic
    private Instant createdAt;
    private int version;         // schema version
}
```

The `payload` must be channel-agnostic. The channel worker decides what to render, not the producer. This decouples event producers from notification rendering logic.

## Fan-Out and Deduplication

### The Deduplication Problem

In distributed systems, duplicate events are inevitable. Retries, network partitions, and at-least-once delivery semantics all produce duplicates. The deduplication key is `tenantId + eventId`. We use Redis with a TTL:

```java
@Component
public class EventDeduplicator {
    
    @Autowired
    private StringRedisTemplate redis;

    public boolean isDuplicate(String tenantId, String eventId) {
        String key = "dedup:" + tenantId + ":" + eventId;
        Boolean wasAbsent = redis.opsForValue().setIfAbsent(key, "1", Duration.ofHours(24));
        return !wasAbsent; // true = duplicate
    }
}
```

The 24-hour TTL is a compromise. It must be longer than the maximum retry window to prevent legitimate redeliveries from being treated as duplicates, but not so long that memory grows unbounded.

### Fan-Out Strategy

When an event targets multiple recipients, the processing layer expands it into per-recipient tasks. These are written to a per-channel Kafka topic:

```
notification-events (raw)
    --> processor --> notification-email
    --> processor --> notification-sms
    --> processor --> notification-push
```

Each channel topic is consumed by a dedicated worker pool. This isolation means a slow email API does not block SMS delivery.

## Channel Worker Design

### Worker Configuration

Each channel worker is a Kubernetes Deployment. The number of replicas is tuned based on the channel's API rate limits:

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: notification-email-worker
spec:
  replicas: 12
  template:
    spec:
      containers:
        - name: worker
          image: notification-email-worker:1.4.2
          resources:
            requests:
              memory: "256Mi"
              cpu: "250m"
            limits:
              memory: "512Mi"
              cpu: "500m"
          env:
            - name: KAFKA_TOPIC
              value: "notification-email"
            - name: EMAIL_API_RATE_LIMIT
              value: "100"  # requests per second per instance
```

### Handling Rate Limits

Email and SMS providers have strict rate limits. The worker uses a token bucket limiter:

```java
public class RateLimitedChannelClient {
    
    private final Semaphore rateLimiter;
    private final ChannelClient client;

    public RateLimitedChannelClient(ChannelClient client, int permitsPerSecond) {
        this.client = client;
        this.rateLimiter = new Semaphore(permitsPerSecond);
        // Schedule a background task to release permits every second
    }

    public DeliveryResult send(RecipientTask task) throws InterruptedException {
        rateLimiter.acquire();
        try {
            return client.send(task);
        } finally {
            rateLimiter.release();
        }
    }
}
```

When the channel returns a 429 or 503, the worker does not retry immediately. Instead, it publishes the task to a dead-letter topic with exponential backoff. A separate retry consumer picks it up after the backoff period.

```java
public void handleDeliveryFailure(RecipientTask task, DeliveryResult result) {
    if (isRetryable(result)) {
        int attempt = task.getAttemptCount() + 1;
        long backoffMillis = calculateExponentialBackoff(attempt);
        
        retryProducer.send(
            "notification-email-retry",
            task.tenantId(),
            new RecipientTask(task, attempt, backoffMillis)
        );
    } else {
        deadLetterProducer.send(
            "notification-email-dead",
            task.tenantId(),
            task
        );
        alertService.notify("Channel delivery failed", task);
    }
}
```

## Backpressure and Queue Management

The biggest operational risk is unbounded queue growth. When the email provider is down for 10 minutes, the `notification-email` topic accumulates thousands of messages. The consumer group's lag grows, and when the provider recovers, the workers must drain the backlog without overwhelming the provider.

We implement two defenses:

1. **Consumer rate limiting**: The worker paces itself using the `poll` timeout and sleep. It never consumes faster than the channel can deliver.
2. **Kafka partition count**: The number of partitions determines the maximum parallelism. We set partitions equal to the maximum concurrent workers we will ever run, so scaling out does not hit a partition ceiling.

Monitoring Kafka consumer lag is the primary SLO metric. When lag exceeds a threshold, an alert fires. When lag exceeds a higher threshold, we can temporarily scale workers or shed non-critical notification types.

## Delivery Log and Audit

Every delivery attempt is written to an immutable log:

```sql
CREATE TABLE delivery_log (
    id BIGSERIAL PRIMARY KEY,
    event_id UUID NOT NULL,
    tenant_id VARCHAR(64) NOT NULL,
    channel VARCHAR(16) NOT NULL,  -- email, sms, push
    recipient_hash VARCHAR(64) NOT NULL,  -- SHA-256 of recipient
    status VARCHAR(16) NOT NULL,  -- pending, sent, delivered, failed, bounced
    attempt_count SMALLINT NOT NULL DEFAULT 1,
    sent_at TIMESTAMPTZ,
    delivered_at TIMESTAMPTZ,
    error_code VARCHAR(64),
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

This log powers the user-facing "notification history" feature and is the source of truth for support investigations. Note the `recipient_hash` instead of storing raw email addresses. This preserves privacy while allowing duplicate detection.

## Observability

Every stage emits structured logs with trace IDs:

```bash
# Example log line from email worker
{
  "timestamp": "2024-01-15T09:23:41.123Z",
  "level": "INFO",
  "traceId": "a1b2c3d4",
  "spanId": "e5f6g7h8",
  "service": "notification-email-worker",
  "event": "delivery.attempt",
  "eventId": "550e8400-e29b-41d4-a716-446655440000",
  "tenantId": "acme-corp",
  "channel": "email",
  "status": "sent",
  "attempt": 2,
  "latencyMs": 342
}
```

We use these to build end-to-end traces in Jaeger. When a user reports "I didn't get my email," support can query by `event_id` and see the exact status of each delivery attempt.

## Key Takeaways

- **Kafka over RabbitMQ** for notification systems because replayability is critical for channel failures and bug fixes.
- **Decouple event producers from channel rendering** by keeping the event schema channel-agnostic.
- **Deduplicate early** using Redis with a TTL that exceeds your maximum retry window.
- **Isolate channel workers** so a slow or failing provider does not block other channels.
- **Implement exponential backoff** for retries and route permanent failures to dead-letter queues.
- **Monitor consumer lag** as your primary SLO metric and set alerts before user impact occurs.
- **Write every delivery attempt** to an audit log using hashed recipient identifiers for privacy.