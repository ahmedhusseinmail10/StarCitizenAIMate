# Patch management
Separate LIVE/PTU/EPTU manifests by exact game build. Record provenance and SHA-256, schema version, compatible model range. Stage updates, validate schema and hashes, run regression, activate atomically, retain last known good. Data-only update when possible; retrain only for changed visual behavior. No automatic scraping or patch implementation yet.
