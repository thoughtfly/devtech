---
title: "Streaming LLM Responses with Server-Sent Events in Java"
date: 2026-12-21
tags: ["Java", "Spring Boot", "WebFlux", "Server-Sent Events", "LLM", "Generative AI", "Backend Development"]
categories: ["Java", "Spring Framework", "AI Engineering"]
cover: "https://images.unsplash.com/photo-1759661881353-5b9cc55e1cf4?w=1200&q=80&fit=crop&fm=webp"
description: "Implement real-time LLM response streaming in Java using Server-Sent Events. Learn Spring Boot patterns, WebFlux integration, and client-side handling."
---

## The Problem with Synchronous LLM Responses

Building applications with Large Language Models (LLMs) is no longer just about prompt engineering; it is about user experience. When a model takes anywhere from 3 to 30 seconds to generate a complete response, a standard HTTP POST request leaves users staring at a loading spinner. This creates anxiety and a perceived performance bottleneck, even if the backend is operating efficiently.

The solution lies in streaming. Instead of waiting for the entire token sequence to be generated, we can emit chunks of text as they are produced. In modern web development, **Server-Sent Events (SSE)** are the de facto standard for unidirectional, server-to-client streaming. Unlike WebSockets, SSE is built on standard HTTP, requires no complex handshakes, and works seamlessly with HTTP/2. 

In this post, we will implement a robust SSE streaming endpoint in Java. We will use Spring WebFlux to handle reactive streams and demonstrate how to bridge a synchronous LLM client into a non-blocking event pipeline. We will also cover the necessary front-end JavaScript to render these streams smoothly.

## Why SSE over WebSockets?

Before diving into code, let's clarify the architectural choice. WebSockets are full-duplex, meaning the client and server can send data to each other at any time. SSE is half-duplex; the server pushes to the client, but the client cannot push back through the same channel (it uses a separate HTTP request for input).

For LLM applications, this distinction is critical:
1.  **Input is discrete:** The user types a prompt and hits "Submit." This is a standard HTTP request.
2.  **Output is continuous:** The model streams tokens. This is a push stream.

SSE is lighter, easier to debug with standard HTTP tools, and automatically handles reconnection via the `Last-Event-ID` header. Unless you are building a real-time chat application where the user can interrupt mid-generation or send context updates, SSE is the superior choice.

## Implementation Strategy with Spring WebFlux

Spring Boot's traditional MVC stack is thread-per-request, which is ill-suited for long-lived SSE connections that might hold resources for seconds. **Spring WebFlux** provides a reactive, non-blocking model that excels at this use case. It allows us to map `Flux<String>` (an asynchronous stream of strings) directly to SSE events without blocking thread pools.

### 1. Setting Up the Dependencies

Ensure your `pom.xml` includes the WebFlux starter and your chosen LLM client library. For this example, we will assume a hypothetical `llm-client` library that provides a reactive API.

```xml
<dependency>
    <groupId>org.springframework.boot</groupId>
    <artifactId>spring-boot-starter-webflux</artifactId>
</dependency>
```

### 2. Creating the Streaming Endpoint

We need an endpoint that accepts a prompt and returns a `SseEmitter` or, more preferably in WebFlux, a `Flux<ServerSentEvent>`. The latter is more type-safe and integrates better with the reactive ecosystem.

```java
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.http.codec.ServerSentEvent;
import reactor.core.publisher.Flux;

@RestController
@RequestMapping("/api/chat")
public class ChatController {

    private final LlmService llmService;

    public ChatController(LlmService llmService) {
        this.llmService = llmService;
    }

    @PostMapping(value = "/stream", produces = "text/event-stream")
    public Flux<ServerSentEvent<String>> streamResponse(@RequestBody ChatRequest request) {
        
        // 1. Get the reactive stream of tokens from the LLM service
        Flux<String> tokenStream = llmService.generateStream(request.getPrompt());
        
        // 2. Map tokens to SSE events
        Flux<ServerSentEvent<String>> eventStream = tokenStream
                .map(token -> ServerSentEvent.builder(token)
                        .event("token")
                        .id(System.currentTimeMillis() + "") // Optional: for reconnection
                        .build());

        // 3. Add a completion signal
        Flux<ServerSentEvent<String>> completionSignal = Flux.just(
            ServerSentEvent.builder("[DONE]")
                .event("complete")
                .build()
        );

        return Flux.concat(eventStream, completionSignal);
    }
}
```

**Key Observations:**
*   **`produces = "text/event-stream"`:** This MIME type is crucial. It tells the browser's `EventSource` API to treat the response as an SSE stream.
*   **`ServerSentEvent`:** We explicitly define the event type (`token` vs `complete`). This allows the client to handle logic differently for data chunks vs. the end-of-stream signal.
*   **`Flux.concat`:** We chain the token stream with a final completion event. This ensures the client knows when to stop listening.

### 3. The LLM Service Abstraction

In production, your LLM provider (OpenAI, Anthropic, HuggingFace) will have its own streaming API. Let's assume our `LlmService` wraps the provider's reactive client.

```java
import org.springframework.stereotype.Service;
import reactor.core.publisher.Flux;

@Service
public class LlmService {

    private final LlmClient client; // Hypothetical client

    public LlmService(LlmClient client) {
        this.client = client;
    }

    public Flux<String> generateStream(String prompt) {
        // Most modern LLM clients provide a reactive stream of tokens
        return client.streamCompletion(prompt)
                .map(CompletionChunk::getDeltaContent)
                .filter(content -> !content.isEmpty());
    }
}
```

If you are using a synchronous client that blocks, you **must** bridge it to the reactive world to avoid blocking the event loop. You can use `Flux.fromCallable` combined with `subscribeOn(Schedulers.boundedElastic())`, but prefer native reactive clients if available.

```
// WARNING: Do NOT use this pattern in a high-throughput WebFlux environment
// unless necessary. It bridges sync to async.
Flux<String> bridgeStream = Flux.fromCallable(() -> blockingLlmCall(prompt))
    .subscribeOn(Schedulers.boundedElastic())
    .flatMapIterable(chunk -> splitIntoTokens(chunk));
```

### 4. Handling Backpressure and Error Propagation

SSE connections are long-lived. If the client disconnects, the upstream LLM generation should ideally stop to save resources. In WebFlux, cancellation of the `Flux` subscription automatically propagates to the upstream source if implemented correctly.

To handle errors gracefully, wrap your stream with `doOnError`:

```java
return tokenStream
    .onErrorResume(e -> {
        log.error("LLM stream error: {}", e.getMessage());
        // Emit an error event instead of closing the connection silently
        return Flux.just(ServerSentEvent.builder("[ERROR]")
            .event("error")
            .build());
    });
```

This ensures the front-end can display a user-friendly error message rather than the connection just dropping.

## Client-Side Implementation: Rendering the Stream

On the front-end, we use the native `EventSource` API. However, there is a catch: `EventSource` only supports GET requests. Since LLM prompts are usually POSTed, we have two options:
1.  **GET with Query Params:** `EventSource("/api/chat/stream?prompt=..." )`
2.  **Fetch API:** Use `fetch` to handle POST requests and manually parse the SSE stream.

Option 2 is more secure and flexible. Here is how to handle a POST-based SSE stream in JavaScript.

```javascript
async function streamLlmResponse(prompt) {
    const response = await fetch('/api/chat/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt: prompt })
    });

    const reader = response.body.getReader();
    const decoder = new TextDecoder('utf-8');
    
    let buffer = '';
    const outputElement = document.getElementById('chat-output');
    outputElement.innerHTML = '';

    while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        
        // SSE messages are separated by double newlines
        const messages = buffer.split('\n\n');
        buffer = messages.pop(); // Keep the incomplete message in the buffer

        for (const message of messages) {
            if (!message) continue;
            
            const lines = message.split('\n');
            for (const line of lines) {
                if (line.startsWith('data:')) {
                    const data = line.slice(5).trim();
                    
                    if (data === '[DONE]') {
                        return; 
                    }
                    
                    // Append token to DOM
                    const span = document.createElement('span');
                    span.textContent = data + ' ';
                    outputElement.appendChild(span);
                    
                    // Auto-scroll to bottom
                    outputElement.scrollTop = outputElement.scrollHeight;
                } else if (line.startsWith('event:')) {
                    // Handle specific events like 'error' or 'complete'
                    const eventType = line.slice(6).trim();
                    if (eventType === 'error') {
                        console.error('Stream error detected');
                    }
                }
            }
        }
    }
}
```

**Why Manual Parsing?**
The `EventSource` object in browsers is convenient but rigid. By using `fetch` and manually parsing the stream, we maintain control over the request method (POST), headers (auth tokens), and error handling. This is the standard approach for professional LLM integration.

## Best Practices for Production

1.  **Keep-Alive Comments:**
    Some intermediate proxies or load balancers may close idle SSE connections after 60 seconds. To prevent this, send a comment line (starts with `:`) every 15-30 seconds.
    
    In Spring WebFlux, you can schedule this using `Flux.interval` and `Flux.merge`:
    
    ```java
    Flux<String> keepAlive = Flux.interval(Duration.ofSeconds(15))
        .map(i -> ": ping\n"); // SSE comment
        
    Flux<String> dataAndKeepAlive = Flux.merge(tokenStream, keepAlive);
    ```

2.  **Content-Type Validation:**
    Ensure your API gateway or nginx configuration does not buffer the response. In Nginx, you must set `proxy_buffering off;` for the SSE location block to ensure chunks are flushed immediately to the client.

    ```yaml
    # nginx.conf snippet
    location /api/chat/stream {
        proxy_pass http://backend;
        proxy_http_version 1.1;
        proxy_set_header Connection '';
        proxy_buffering off;
        proxy_cache off;
    }
    ```

3.  **Reconnection Logic:**
    If using native `EventSource`, it auto-reconnects. With `fetch`, you must implement a retry mechanism. Store the last received token count or timestamp, and allow the client to request a resume from that point if the stream breaks. This requires the server to be stateful or to support resumable streams, which is complex. For most LLM use cases, it is simpler to just ask the user to retry on failure.

4.  **Token Limits:**
    Always enforce maximum token limits on the LLM generation to prevent runaway costs and excessive stream duration.

## Debugging SSE in Java

Testing SSE streams can be tricky because standard HTTP clients often wait for the full response. Use the `websocat` tool or `curl` in verbose mode.

```bash
# Using curl to view the raw stream
# Note: -N disables buffering
-curl -N -X POST \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Tell me a joke"}' \
  http://localhost:8080/api/chat/stream
```

You should see lines like:
```
: ping

data: The

data: quick

data: brown

```

If you do not see the data immediately, check your proxy buffering settings.

## Conclusion: Building Smoother AI Experiences

Streaming LLM responses is not just a UI trick; it is a fundamental architectural shift that improves perceived performance and resource utilization. By leveraging Spring WebFlux and SSE, you can build scalable, non-blocking backends that deliver real-time AI interactions. The key lies in proper abstraction of the LLM client, careful handling of backpressure, and a robust front-end parser. As LLMs become more integral to user workflows, the quality of the streaming experience will be a differentiator for your application.

## Key Takeaways

*   **SSE is Ideal for LLMs:** Server-Sent Events are the preferred protocol for unidirectional streaming of LLM tokens, offering simplicity and HTTP-native compatibility.
*   **Use Spring WebFlux:** Reactive frameworks allow you to handle long-lived SSE connections without blocking thread pools, ensuring high scalability.
*   **POST vs. GET:** While native `EventSource` supports GET, using `fetch` with manual stream parsing in JavaScript allows for POST requests and better control over authentication and error handling.
*   **Proxy Configuration:** Ensure your reverse proxy (Nginx, HAProxy) has buffering disabled for SSE endpoints to prevent delays in token delivery.
*   **Keep-Alive Signals:** Regularly ping the SSE stream to prevent intermediate network devices from terminating the connection during long generations.