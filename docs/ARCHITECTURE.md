# Architecture

Zukunft Tradebot is organized as a modular platform. Each component can run independently, while the backend provides the natural integration boundary for a complete deployment.

## Component boundaries

| Component | Responsibility | Should not own |
| --- | --- | --- |
| Frontend | User experience, visualization, and interaction | Exchange secrets or direct order signing |
| Backend | Authentication, APIs, persistence, orchestration, and policy | Strategy-specific user-interface logic |
| Classic strategies | Explainable indicator calculations and interactive research | Customer identity or account persistence |
| RL research lab | PPO experiments, evaluation, monitoring, and testnet adapters | Production guarantees or unrestricted execution |

## Recommended data flow

1. The frontend calls versioned backend endpoints.
2. The backend validates identity, input, and authorization.
3. Strategy services receive normalized market data and return signals or analysis.
4. The backend stores auditable results and applies risk controls.
5. Any execution adapter uses restricted testnet credentials by default.
6. Results return through the backend; secrets never reach the browser.

## Integration guidance

- Define stable JSON contracts before coupling components.
- Put exchange adapters behind an interface so providers and testnets are replaceable.
- Separate signal generation from order execution.
- Require explicit limits for position size, loss, frequency, and exposure.
- Record strategy version, input data, decision, and execution result for every action.
- Use queues for long-running research or worker jobs instead of holding API requests open.

## Deployment shape

A production-oriented deployment would normally place the frontend behind a CDN or web server, run the backend as a separately scaled service, use managed PostgreSQL, and isolate strategy workers on a private network. Secrets should come from a secrets manager rather than files committed to Git.

The current repository is a development and research foundation. Validate behavior, performance, and risk controls independently before considering real-market use.
