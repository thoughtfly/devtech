---
title: "Building a Code Review Assistant with LLMs and Java"
date: 2026-12-20
tags: ["Java", "Spring Boot", "LLM", "DevTools", "Code Review"]
categories: ["Java"]
cover: "https://images.unsplash.com/photo-1517650862521-d580d5348145?w=1200&q=80&fit=crop&fm=webp"
description: "Learn how to build a production-grade AI code review assistant using Java, Spring Boot, and LLMs. This guide covers architecture, prompt engineering, and imp..."
---

# Building a Code Review Assistant with LLMs and Java

## Introduction

Code review is one of the most critical, yet time-consuming, activities in any software development lifecycle. While traditional static analysis tools (like SonarQube or Checkstyle) excel at detecting syntactic errors and known vulnerability patterns, they often lack the contextual understanding required to provide actionable, business-logic-specific feedback. Large Language Models (LLMs) have changed this landscape by introducing semantic awareness into the review process.

In this post, I will walk you through the architecture and implementation of a sophisticated Code Review Assistant built with Java and Spring Boot. This system leverages LLMs to analyze diffs, identify potential logical flaws, and suggest refactoring improvements, all while maintaining a robust, type-safe backend structure.

## System Architecture

A production-ready code review assistant is not just a simple API call to a language model. It involves several layers:

1.  **Ingestion Layer**: Handles git diffs, file changes, and project context.
2.  **Context Engine**: Assembles relevant code snippets and project metadata to maximize the LLM's window utilization.
3.  **LLM Gateway**: Abstracts the underlying model provider (OpenAI, Anthropic, or local models) and manages retries and token limits.
4.  **Response Parser**: Converts natural language feedback into structured JSON for frontend consumption.

We will implement this using Spring Boot to leverage dependency injection and asynchronous processing capabilities.

## Step 1: Defining the Data Model

First, we need a robust domain model to represent code changes and the resulting feedback. Avoiding `String` blobs for all data is crucial for testability and frontend integration.

```java
package com.example.codeassist.domain;

import lombok.Builder;
import lombok.Data;
import java.util.List;

@Data
@Builder
public class DiffContext {
    private String filePath;
    private String originalContent;
    private String modifiedContent;
    private List<String> relatedFiles;
    private String projectLanguage;
}

@Data
@Builder
public class ReviewFeedback {
    private String summary;
    private List<Issue> issues;
    private List<String> suggestions;
    private Severity overallSeverity;
}

@Data
@Builder
public class Issue {
    private String lineStart;
    private String lineEnd;
    private String category; // e.g., SECURITY, LOGIC, STYLE
    private String description;
    private String codeSuggestion;
}

public enum Severity {
    LOW, MEDIUM, HIGH, CRITICAL
}
```

## Step 2: The LLM Gateway Service

Directly calling LLM APIs inside your business logic creates tight coupling. Instead, create a service that handles the heavy lifting: prompt construction, API invocation, and error handling. We will use the `WebClient` from Spring WebFlux for non-blocking I/O.

### Prompt Engineering for Code Review

The quality of the output depends heavily on the system prompt. We need to instruct the model to act as a senior engineer, focusing on specific categories of issues.

```java
package com.example.codeassist.service;

import org.springframework.stereotype.Service;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.example.codeassist.domain.*;

import java.util.List;
import java.util.Map;
import java.util.HashMap;

@Service
public class LlmReviewService {

    private final WebClient webClient; // Assume configured in config
    private final ObjectMapper objectMapper;

    public LlmReviewService(WebClient webClient, ObjectMapper objectMapper) {
        this.webClient = webClient;
        this.objectMapper = objectMapper;
    }

    public ReviewFeedback generateReview(DiffContext context) throws Exception {
        String systemPrompt = buildSystemPrompt();
        String userPrompt = buildUserPrompt(context);

        Map<String, String> headers = new HashMap<>();
        headers.put("Authorization", "Bearer " + apiKey);
        
        // Example using OpenAI-compatible API structure
        Map<String, Object> body = Map.of(
            "model", "gpt-4-turbo",
            "messages", List.of(
                Map.of("role", "system", "content", systemPrompt),
                Map.of("role", "user", "content", userPrompt)
            ),
            "temperature", 0.2 // Lower temp for consistent code advice
        );

        String responseText = webClient.post()
            .uri("/chat/completions")
            .headers(h -> h.addAll(headers))
            .bodyValue(body)
            .retrieve()
            .bodyToMono(String.class)
            .block();

        return parseResponse(responseText);
    }

    private String buildSystemPrompt() {
        return "You are an expert senior Java developer. " +
               "Analyze the provided code diff for logical errors, security vulnerabilities, and performance issues. " +
               "Return your findings strictly in JSON format. " +
               "Do not include markdown code blocks in the JSON string values.";
    }

    private String buildUserPrompt(DiffContext context) {
        return "File: " + context.getFilePath() + "\n" +
               "Language: " + context.getProjectLanguage() + "\n" +
               "Diff:\n" +
               context.getOriginalContent() + "\n" +
               context.getModifiedContent();
    }
    
    private ReviewFeedback parseResponse(String responseText) throws Exception {
        // In a real app, you'd want robust JSON extraction from LLM output
        return objectMapper.readValue(responseText, ReviewFeedback.class);
    }
}
```

## Step 3: Context Management and Token Limiting

LLMs have limited context windows. Sending an entire 5,000-line file is inefficient and expensive. We need a strategy to slice the diff into meaningful chunks.

### The Chunking Strategy

For large diffs, we identify changed hunk regions and include surrounding context (e.g., 10 lines before and after). This ensures the LLM understands the variable scope and method signatures without flooding the prompt with irrelevant code.

```java
public class ContextBuilder {
    
    public String buildOptimizedContext(DiffContext context) {
        String diff = computeDiff(context.getOriginalContent(), context.getModifiedContent());
        
        // Split diff into hunks
        List<String> hunks = splitIntoHunks(diff);
        
        StringBuilder contextBuilder = new StringBuilder();
        for (String hunk : hunks) {
            contextBuilder.append(hunk).append("\n---\n");
            // Ensure total size doesn't exceed 4000 characters for safety
            if (contextBuilder.length() > 4000) break;
        }
        
        return contextBuilder.toString();
    }
}
```

## Step 4: Exposing the API with Spring Boot

We create a REST endpoint to trigger the review. Since LLM calls can take several seconds, it is best practice to return an immediate `202 Accepted` status with a job ID, rather than blocking the HTTP thread. However, for simplicity and demonstration, we will use a synchronous call with a timeout, and note that production systems should use `@Async` or reactive streams.

```java
package com.example.codeassist.controller;

import org.springframework.web.bind.annotation.*;
import com.example.codeassist.domain.*;
import com.example.codeassist.service.LlmReviewService;
import java.util.List;

@RestController
@RequestMapping("/api/review")
public class ReviewController {

    private final LlmReviewService reviewService;

    public ReviewController(LlmReviewService reviewService) {
        this.reviewService = reviewService;
    }

    @PostMapping("/analyze")
    public ResponseEntity<ReviewFeedback> analyze(@RequestBody List<DiffContext> diffs) {
        try {
            // In a real scenario, you might aggregate diffs from multiple files
            // or process them in parallel.
            if (diffs.isEmpty()) {
                return ResponseEntity.badRequest().build();
            }

            ReviewFeedback feedback = reviewService.generateReview(diffs.get(0));
            
            // Here we would persist the result and trigger a webhook/CI step
            return ResponseEntity.ok(feedback);

        } catch (Exception e) {
            // Handle specific LLM errors (rate limit, context overflow)
            return ResponseEntity.status(502).build();
        }
    }
}
```

## Handling Edge Cases and Failure Modes

Building with LLMs in a production environment requires acknowledging that the model is non-deterministic. Here are three critical failure modes and how to handle them in Java:

1.  **Invalid JSON Output**: LLMs sometimes wrap JSON in markdown triple backticks or add explanatory text. You must strip these using regular expressions before passing the string to `ObjectMapper`.
    ```java
    private String cleanJson(String raw) {
        return raw.replaceAll("^\\s*```json\\s*|\\s*```\\s*$", "").trim();
    }
    ```
2.  **Context Overflow**: If the diff is too large, the API will reject the request. Implement a pre-check that counts characters. If it exceeds the limit, truncate the context or split the request into multiple parallel calls.
3.  **Hallucinated Issues**: The model might flag code that doesn't exist. Always validate the `lineStart` and `lineEnd` against the actual file content before displaying them in your UI. If the lines don't match, discard that specific issue.

## Best Practices for Integration

*   **Human-in-the-Loop**: Never let the LLM auto-merge code. Use the assistant to provide *suggestions* that a human engineer must approve.
*   **Prompt Versioning**: Treat your prompts as code. Store them in a database or configuration file so you can roll back if a new prompt causes regression in review quality.
*   **Cost Control**: LLM usage scales with token count. Implement caching for identical diffs to avoid paying for repeated reviews of the same code during flaky CI runs.

## Conclusion

Building a Code Review Assistant in Java is a powerful way to augment your engineering team's capabilities. By combining the structural rigor of the JVM with the semantic power of LLMs, you can create a tool that reduces cognitive load and catches subtle bugs early in the pipeline.

Start by integrating it with your CI/CD pipeline, perhaps as a GitHub Action or GitLab CI job that posts comments directly to pull requests. Begin with low-stakes repositories to calibrate your prompts, and gradually expand to critical infrastructure code.

## Key Takeaways

*   **Architecture Matters**: Separate LLM interaction from business logic using a dedicated Gateway Service.
*   **Prompt Engineering is Code**: Treat system prompts as testable assets; low temperature (0.2-0.5) is preferred for code tasks.
*   **Context Management**: Use hunk-based slicing to stay within token limits while providing enough scope for the LLM.
*   **Robust Parsing**: Always sanitize LLM output before deserializing into Java objects.
*   **Human Supervision**: The assistant is a co-pilot, not an auto-pilot. Always require human approval for significant changes.