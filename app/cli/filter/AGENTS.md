Filter package exposes specification classes

They take parsed keyword rules from app.config (ADR 0006) — constructors accept an optional rules tuple and default via ensure_config()

They expose method `is_satisfied_by(offer: JobOffer): bool` - which is their shared, public interface
