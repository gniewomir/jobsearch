Filter package exposes specification classes 

They take one of the keyword configuration files from <root>/config

They expose method `is_satisfied_by(offer: JobOffer): bool` - which is their shared, public interface

Handling score is out of scope of this package