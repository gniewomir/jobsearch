Filter package exposes specification classes

They take parsed keyword rules injected at construction (ADR 0007) — the pipeline passes the tuples from ensure_config()'s Config DTO (ADR 0006); the specs themselves never read config

They expose method `is_satisfied_by(offer: JobOffer): bool` - which is their shared, public interface
