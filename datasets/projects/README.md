# Target Open-Source Java Projects

This directory documents the **target open-source Java projects** against
which our generated SCL rules can be run by ArchGuard. The actual source
trees are intentionally **not** committed; instead, each entry below lists
the upstream Git URL, the canonical commit, and the package layout that
maps to the document under `datasets/docs/<stem>.md`.

> Why outside Git? The Java sources are external dependencies; checking
> them in would inflate the repository and complicate licensing. The
> golden-standard JSON files do not depend on the Java source — they
> mirror the prose in `datasets/docs/` exactly.

---

## 1. `petclinic` — Spring PetClinic

A canonical reference for the classical Spring 3-tier layered architecture.

| Field | Value |
|---|---|
| Upstream | https://github.com/spring-projects/spring-petclinic |
| Pinned commit | `main` head as of 2026-02 (reproducible via tag `v3.1.0`) |
| License | Apache-2.0 |
| Document | [`../docs/petclinic.md`](../docs/petclinic.md) |
| Golden JSON | [`../golden/petclinic.json`](../golden/petclinic.json) |

**Package structure (relevant subset)**
```
org.springframework.samples.petclinic
├── owner              # combined controller + repository + service
├── vet
├── system
├── model              # domain
└── ...
```

**Note**: The upstream project uses *vertical slices* (e.g. `owner.OwnerController`,
`owner.OwnerService`, `owner.OwnerRepository`) rather than horizontal
layer packages. Our SCL rules therefore rely on **class-name suffix
patterns** (e.g. `.*Controller`, `.*Service`, `.*Repository`) more than on
package patterns when scanning this project. Both styles are covered by
ArchGuard via the same SCL regex.

**Suggested ArchGuard invocation**
```bash
archguard scan \
  --src /path/to/spring-petclinic \
  --rules outputs/scl/petclinic.scl.yaml \
  --language java
```

---

## 2. `eshop-java` — Multi-Module E-Commerce Sample

A modular monolith style project featuring bounded contexts. Used to
exercise our **package_isolation** rules.

| Field | Value |
|---|---|
| Upstream candidate | https://github.com/eugenp/tutorials/tree/master/persistence-modules (or any modular Spring sample) |
| Recommended | https://github.com/dotnet-architecture/eShopOnContainers (Java port) |
| License | MIT (varies by fork) |
| Document | [`../docs/eshop-java.md`](../docs/eshop-java.md) |
| Golden JSON | [`../golden/eshop-java.json`](../golden/eshop-java.json) |

**Package structure (canonical)**
```
com.eshop
├── catalog
│   ├── controller
│   ├── service
│   ├── repository
│   └── domain
├── order
│   └── …
├── user
│   └── …
└── shared
```

**Validation focus**

| SCL rule kind | Why it matters here |
|---|---|
| `package_isolation` | The whole modular boundary is enforced by package access |
| `layer_dependency`  | Each module still follows controller → service → repository |

**Note**: If no off-the-shelf project matches this exact layout, an
acceptable substitute is to **scaffold a minimal demo** with the package
tree shown above and a handful of empty classes. ArchGuard can still
exercise the SCL rules against an otherwise-empty source tree.

---

## 3. `realworld-app` — RealWorld Spring Implementation

The "Conduit"-style blogging API written in Spring Boot, augmented with a
`facade` layer for cross-service orchestration. Used to exercise:

* Extra layer beyond the 3-tier classic;
* **Action reversal**: `controller` allow-listed for `facade` only;
* Implicit reverse-call prohibitions.

| Field | Value |
|---|---|
| Upstream | https://github.com/gothinkster/spring-boot-realworld-example-app |
| Pinned commit | latest `master` as of 2026-02 |
| License | MIT |
| Document | [`../docs/realworld-app.md`](../docs/realworld-app.md) |
| Golden JSON | [`../golden/realworld-app.json`](../golden/realworld-app.json) |

**Package structure (with our annotations)**
```
io.spring.realworld                  # ≈ com.realworld in the design doc
├── api
│   ├── article                       # controller + dto
│   ├── user
│   └── exception
├── application                       # ≈ facade (our terminology)
├── core                              # ≈ service + domain
└── infrastructure
    └── repository                    # ≈ infra.persistence
```

**Adapter note**: The upstream package names differ slightly from the
design document (`io.spring.realworld.application` ↔ `facade`). For a
literal end-to-end scan you have two options:

1. **Rewrite the design document** to use the upstream package names; or
2. **Edit the generated SCL** to use the same regex semantics with
   adjusted layer keywords (e.g. add `application` as an alias of
   `facade` via `compiler.default_layer_patterns` in `settings.yaml`).

---

## End-to-End Reproduction Steps

For each project listed above:

```bash
# 1. Clone the upstream
git clone <upstream-url> /tmp/<stem>

# 2. Run the pipeline (no scan)
cd /home/dongsql-arch-conformance
python -m scripts.run_pipeline \
    --docs datasets/docs \
    --gold datasets/golden \
    --skip-scan

# 3. (Optional) hand over to ArchGuard
archguard scan \
    --src /tmp/<stem> \
    --rules outputs/scl/<stem>.scl.yaml \
    --language java \
    --report outputs/scan-<stem>.json
```

---

## Updating This Document

When adding a new target project:

1. Place the design document under `datasets/docs/<new-stem>.md`.
2. Hand-author the golden JSON under `datasets/golden/<new-stem>.json`.
3. Append a section here with upstream URL, license, and package layout.
4. Run `python -m scripts.run_pipeline --docs datasets/docs --gold datasets/golden`
   to verify the entire flow still passes.