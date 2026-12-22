---
name: kotlin-afk
description: Unattended production Kotlin engineering standards (immutable domain models, sealed results, Kotest property tests, fast Gradle test isolation)
---
# Kotlin AFK Engineering Standards

1. **Immutable Domain Modeling:** Prefer `data class`, `value class`, and `sealed interface` hierarchies for domain states and errors. Avoid mutable shared state and nullable traps (`!!` is forbidden).
2. **Pure Core, Thin Adapters:** Keep domain calculations and validation in pure Kotlin packages without framework annotations so unit and mutation tests execute fast.
3. **Property-Based & Edge-Case Tests:** Pair focused unit tests with Kotest property tests (`checkAll` / `forAll`) or jqwik `@Property` for core invariants (ordering, round-trip serialization, boundary arithmetic).
4. **Clean Resource & Coroutine Lifecycles:** Use `use { ... }` for `Closeable` resources and structured concurrency (`coroutineScope`) rather than `GlobalScope`.
5. **Test-Impact Friendly Layout:** Mirror `src/main/kotlin/<pkg>/<Name>.kt` with `src/test/kotlin/<pkg>/<Name>Test.kt` so Gradle `--tests` impact-scoped mutation testing runs in seconds.
