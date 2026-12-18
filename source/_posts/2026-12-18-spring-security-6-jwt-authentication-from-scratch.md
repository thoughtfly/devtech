---
title: "Spring Security 6: JWT Authentication from Scratch - A Practical Guide"
date: 2026-12-18
tags: [Spring Security, JWT, Java, Authentication, Security]
categories: [Java, Spring Boot]
cover: "https://images.unsplash.com/photo-1791670923044-9fc86953c302?w=1200&q=80&fit=crop&fm=webp"
description: Build secure JWT authentication in Spring Security 6. Learn to configure stateless filters, token generation, and validation with practical Java code examples.
---

## Introduction

Transitioning to Spring Security 6 introduced significant architectural shifts for authentication mechanisms. While many developers rely on auto-configured OAuth2 clients or session-based security, implementing custom JSON Web Token (JWT) authentication requires a deep understanding of the new `SecurityFilterChain` and `HttpSecurity` configurations. 

This guide walks you through building a robust, stateless JWT authentication system from scratch. We will move beyond basic tutorials that often miss critical security nuances, such as CSRF token handling and proper filter ordering in the Spring 6 ecosystem.

## Prerequisites

Before we dive into the code, ensure your `pom.xml` includes the following dependencies. We are using Spring Boot 3.1+ which aligns with Spring Security 6.

```xml
<dependency>
    <groupId>org.springframework.boot</groupId>
    <artifactId>spring-boot-starter-web</artifactId>
</dependency>
<dependency>
    <groupId>org.springframework.boot</groupId>
    <artifactId>spring-boot-starter-security</artifactId>
</dependency>
<dependency>
    <groupId>io.jsonwebtoken</groupId>
    <artifactId>jjwt-api</artifactId>
    <version>0.11.5</version>
</dependency>
<dependency>
    <groupId>io.jsonwebtoken</groupId>
    <artifactId>jjwt-impl</artifactId>
    <version>0.11.5</version>
    <scope>runtime</scope>
</dependency>
<dependency>
    <groupId>io.jsonwebtoken</groupId>
    <artifactId>jjwt-jackson</artifactId>
    <version>0.11.5</version>
    <scope>runtime</scope>
</dependency>
```

## Step 1: Define the JWT Provider

First, we need a service to generate and validate tokens. Security is not just about the framework; it's about the cryptography. We will use a `JwtsProvider` class that handles signing keys securely.

```java
import io.jsonwebtoken.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import javax.annotation.PostConstruct;
import javax.crypto.SecretKey;
import java.security.KeyFactory;
import java.security.spec.X509EncodedKeySpec;
import java.util.Date;

@Component
public class JwtsProvider {

    @Value("${app.jwt-secret}")
    private String jwtSecret;

    @Value("${app.jwt-expiration-msec}")
    private int jwtExpirationInMs;

    private SecretKey getSigningKey() {
        byte[] keyBytes = jwtSecret.getBytes();
        SecretKey secretKey = Keys.hmacShaKeyFor(keyBytes);
        return secretKey;
    }

    public String createToken(String username) {
        Date now = new Date();
        Date expiryDate = new Date(now.getTime() + jwtExpirationInMs);

        return Jwts.builder()
                .setSubject(username)
                .issuedAt(now)
                .setExpiration(expiryDate)
                .signWith(getSigningKey(), SignatureAlgorithm.HS512)
                .compact();
    }

    public String getUsername(String token) {
        Claims claims = Jwts.parser()
                .setSigningKey(getSigningKey())
                .build()
                .parseClaimsJws(token)
                .getBody();
        return claims.getSubject();
    }

    public boolean validateToken(String authToken) {
        try {
            Jwts.parser().setSigningKey(getSigningKey()).build().parse(authToken);
            return true;
        } catch (MalformedJwtException | ExpiredJwtException | SignatureException e) {
            return false;
        }
    }
}
```

**Security Note:** In production, never hardcode your secret. Use environment variables or a secrets manager. The `application.yml` should look like this:

```yaml
app:
  jwt-secret: ThisIsASecretKeyThatIsLongEnoughForHmacSha512Algorithm!!
  jwt-expiration-msec: 3600000
```

## Step 2: Implement Authentication Provider

Spring Security requires an `AuthenticationProvider` to convert the credentials from the request into a principal object. We will extract the token from the HTTP header, validate it, and load the user details.

```java
import org.springframework.security.authentication.BadCredentialsException;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.AuthenticationException;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.security.core.userdetails.UserDetailsService;
import org.springframework.security.core.userdetails.UsernameNotFoundException;
import org.springframework.stereotype.Component;

import java.util.List;

@Component
public class JwtAuthenticationProvider implements AuthenticationProvider {

    private final JwtTokenValidator tokenValidator;
    private final UserDetailsService userDetailsService;

    public JwtAuthenticationProvider(JwtTokenValidator tokenValidator, UserDetailsService userDetailsService) {
        this.tokenValidator = tokenValidator;
        this.userDetailsService = userDetailsService;
    }

    @Override
    public Authentication authenticate(Authentication authentication) throws AuthenticationException {
        String username = (String) authentication.getCredentials();
        
        if (!tokenValidator.validateToken(username)) {
            throw new BadCredentialsException("Invalid authentication credential");
        }

        UserDetails userDetails = userDetailsService.loadUserByUsername(username);
        return new UsernamePasswordAuthenticationToken(userDetails, username, List.of(new SimpleGrantedAuthority("ROLE_USER")));
    }

    @Override
    public boolean supports(Class<?> authentication) {
        return UsernamePasswordAuthenticationToken.class.isAssignableFrom(authentication);
    }
}
```

## Step 3: Configure SecurityFilterChain

In Spring Security 6, you can no longer rely on the old `WebSecurityConfigurerAdapter`. We must define the filter chain explicitly. This is where we disable CSRF (for stateless APIs) and configure exception handling.

```java
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configuration.EnableWebSecurity;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.authentication.UsernamePasswordAuthenticationFilter;

import javax.servlet.Filter;

@Configuration
@EnableWebSecurity
public class SecurityConfig {

    private final JwtAuthenticationEntryPoint jwtAuthenticationEntryPoint;
    private final JwtAccessDeniedHandler jwtAccessDeniedHandler;
    private final JwtRequestFilter jwtRequestFilter;

    public SecurityConfig(JwtAuthenticationEntryPoint jwtAuthenticationEntryPoint, JwtAccessDeniedHandler jwtAccessDeniedHandler, JwtRequestFilter jwtRequestFilter) {
        this.jwtAuthenticationEntryPoint = jwtAuthenticationEntryPoint;
        this.jwtAccessDeniedHandler = jwtAccessDeniedHandler;
        this.jwtRequestFilter = jwtRequestFilter;
    }

    @Bean
    public SecurityFilterChain securityFilterChain(HttpSecurity http) throws Exception {
        http
            // For stateless, disable CSRF
            .csrf(csrf -> csrf.disable())
            .sessionManagement(session -> session.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
            .exceptionHandling(exceptions -> exceptions
                .authenticationEntryPoint(jwtAuthenticationEntryPoint)
                .accessDeniedHandler(jwtAccessDeniedHandler))
            .authorizeHttpRequests(auth -> auth
                .requestMatchers("/api/auth/**").permitAll()
                .anyRequest().authenticated()
            )
            .addFilterBefore(jwtRequestFilter, UsernamePasswordAuthenticationFilter.class);

        return http.build();
    }
}
```

## Step 4: The Custom Filter

The `JwtRequestFilter` is the heart of our authentication flow. It intercepts incoming requests, extracts the token, and sets the security context if valid.

```java
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.security.core.userdetails.UserDetailsService;
import org.springframework.security.web.authentication.WebAuthenticationDetailsSource;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

import javax.servlet.FilterChain;
import javax.servlet.ServletException;
import javax.servlet.http.HttpServletRequest;
import javax.servlet.http.HttpServletResponse;
import java.io.IOException;

@Component
public class JwtRequestFilter extends OncePerRequestFilter {

    private final JwtAuthenticationProvider jwtAuthenticationProvider;
    private final UserDetailsService userDetailsService;

    public JwtRequestFilter(JwtAuthenticationProvider jwtAuthenticationProvider, UserDetailsService userDetailsService) {
        this.jwtAuthenticationProvider = jwtAuthenticationProvider;
        this.userDetailsService = userDetailsService;
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain filterChain) throws ServletException, IOException {
        String header = request.getHeader("Authorization");
        String jwt = null;
        String username;

        if (header != null && header.startsWith("Bearer ")) {
            jwt = header.substring(7);
            username = jwtAuthenticationProvider.getUsernameFromToken(jwt);

            if (username != null && SecurityContextHolder.getContext().getAuthentication() == null) {
                UserDetails userDetails = this.userDetailsService.loadUserByUsername(username);

                if (jwtAuthenticationProvider.validateToken(jwt)) {
                    UsernamePasswordAuthenticationToken authToken = new UsernamePasswordAuthenticationToken(
                        userDetails, 
                        null, 
                        userDetails.getAuthorities()
                    );
                    authToken.setDetails(new WebAuthenticationDetailsSource().buildDetails(request));
                    
                    SecurityContextHolder.getContext().setAuthentication(authToken);
                }
            }
        }
        
        filterChain.doFilter(request, response);
    }
}
```

## Handling Access Denied and 401 Errors

Spring Security 6 uses specific handlers for unauthorized access. If a token is missing or invalid, we need to return a clean JSON error, not an HTML page. 

```java
import org.springframework.security.access.AccessDeniedException;
import org.springframework.security.core.AuthenticationException;
import org.springframework.security.web.AuthenticationEntryPoint;
import org.springframework.security.web.access.AccessDeniedHandler;
import org.springframework.stereotype.Component;

import javax.servlet.http.HttpServletResponse;
import java.io.IOException;

@Component
public class JwtAuthenticationEntryPoint implements AuthenticationEntryPoint {
    @Override
    public void commence(HttpServletRequest request, HttpServletResponse response, AuthenticationException authException) throws IOException {
        response.sendError(HttpServletResponse.SC_UNAUTHORIZED, "JWT Token is missing or invalid");
    }
}

@Component
public class JwtAccessDeniedHandler implements AccessDeniedHandler {
    @Override
    public void handle(HttpServletRequest request, HttpServletResponse response, AccessDeniedException accessDeniedException) throws IOException {
        response.sendError(HttpServletResponse.SC_FORBIDDEN, "You are not authorized to access this resource");
    }
}
```

## Testing the Implementation

You can test your API using cURL. First, obtain a token (assuming you have an `/api/auth/login` endpoint that calls `JwtsProvider.createToken`).

```bash
# Get Token
TOKEN=$(curl -X POST http://localhost:8080/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username": "admin", "password": "admin"}' | jq -r '.token')

# Use Token
Curl -X GET http://localhost:8080/api/protected/resource \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json"
```

## Performance Considerations

Stateless authentication is fast, but there is a trade-off. Every request now requires a database lookup (via `UserDetailsService`) to load the user authorities. If you are scaling to thousands of requests per second, consider caching user details using Spring Cache or Redis to avoid hitting the database on every single request. 

Additionally, be mindful of token size. JWTs are base64 encoded, so adding too many claims will bloat your HTTP headers. Keep claims minimal (username, expiry, roles).

## Key Takeaways

*   **Spring Security 6 Changes:** Never use `WebSecurityConfigurerAdapter` anymore. Use `SecurityFilterChain` beans to define configuration.
*   **Stateless Configuration:** Setting `SessionCreationPolicy.STATELESS` is critical for API backends. It prevents Spring Security from trying to create a session ID cookie.
*   **CSRF Disable:** For REST APIs that use Bearer tokens, CSRF protection is generally disabled because tokens are not automatically sent by the browser (unlike cookies). However, if you ever switch to cookie-based storage of JWTs, you must re-enable CSRF.
*   **Filter Order:** Your custom `JwtRequestFilter` must be added *before* the `UsernamePasswordAuthenticationFilter` to ensure the token is validated before standard authentication logic runs.
*   **Cryptographic Security:** Always use strong algorithms (HS512 or RS256) and manage your secret keys via environment variables, never in code.