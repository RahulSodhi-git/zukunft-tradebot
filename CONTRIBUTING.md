# Contributing

Thanks for helping improve Zukunft Tradebot.

## Before you start

1. Search existing issues and pull requests.
2. Open an issue before a large architectural or behavioral change.
3. Choose the component that owns the change and read its local README.
4. Never include real credentials, customer data, or exchange account details.

## Development workflow

1. Create a short-lived branch from `main`.
2. Keep commits focused and descriptive.
3. Add or update tests for behavioral changes.
4. Run the relevant component checks locally.
5. Explain the problem, solution, validation, and risk in the pull request.

## Pull-request checklist

- [ ] The change has one clear purpose.
- [ ] Documentation reflects changed setup or behavior.
- [ ] Tests or checks cover the important path.
- [ ] No `.env`, secrets, generated caches, or local databases are included.
- [ ] Trading-related changes use testnet or mocked execution for validation.
- [ ] Experimental limitations are stated honestly.

## Commit style

Use short, imperative subjects such as `Add strategy health endpoint` or `Fix dashboard date filtering`. Add context in the commit body when the reason is not obvious from the diff.

## Responsible scope

Contributions must not imply guaranteed returns or financial outcomes. Security controls, auditability, and user-visible risk explanations are part of the product—not optional extras.
