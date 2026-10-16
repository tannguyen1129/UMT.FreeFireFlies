# Safe Hybrid Prospective Validation

- [x] Implement and test all nine explainable selector outcomes.
- [x] Freeze Q95 H2/H3 from eligible historical train/validation only.
- [x] Commit and hash the machine-readable preregistration.
- [x] Audit collector health without inspecting future outcomes.

## Freeze checkpoint
- [x] Verify selector/protocol/manifests were frozen before the future start; otherwise move the dates forward.

## After the untouched 30-day window
- [ ] Build and verify the immutable future dataset.
- [ ] Run persistence, raw dynamic and hybrid on exact common keys.
- [ ] Execute the one-shot all-criteria gate and publish every result.
