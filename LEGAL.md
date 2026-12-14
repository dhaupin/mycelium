# Legal, naming, and disclosures

> **The operative license is the MIT license in [LICENSE](LICENSE).** This
> document records naming facts and operational disclosures. It does not grant
> or narrow rights on its own, and it is not legal advice.

> **Version 1.1** | **mycelium-db 0.3.0 research preview** | Last reviewed
> 2026-12-14

## License

**MIT.** You may use, copy, modify, merge, publish, distribute, sublicense, and
sell copies of this software under the terms in [LICENSE](LICENSE), including
the copyright and permission notice.

- **Commercial use:** allowed under MIT.
- **No supplementary license conditions:** nothing in this document adds a
  restriction to the MIT grant.
- **Contributions:** by opening a pull request you license your contribution
  under the project's MIT license. You retain copyright in your contribution.
- **No CLA:** contributions are accepted under MIT; use `git commit -s` for DCO
  sign-off. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Naming and non-affiliation

### "Mycelium"

"Mycelium" is a common biological term for a fungal network. It is used here as
a descriptive technical name for a storage engine. We have not filed a USPTO
registration for this project; any asserted rights are common-law use only. We
do not claim exclusive rights in the word "mycelium".

This project is independent from, and not endorsed by, any other product,
company, dataset, or project called Mycelium, including:

- **Mycelium Network / mycelium.global** — an open-access corporate carbon
  emissions database. We are not affiliated with it and do not provide carbon,
  emissions, sustainability, or ESG data.
- Other unrelated "Mycelium" software, storage, network, or database projects.

The package name **`mycelium-db`** is used to identify this project. It is not a
claim of affiliation with any carbon-accounting or emissions database.

### "MYCS3"

**NOAA's MYCS3** is the National Geodetic Survey's **Multi-Year CORS Solution
3**, a GNSS/geodetic product aligned to ITRF2020. It publishes station
coordinates, velocities, and related geospatial products. See the official
pages:

- <https://geodesy.noaa.gov/CORS/news/mycs3/mycs3.shtml>
- <https://www.ngs.noaa.gov/CORS/data.shtml>

This project's `MYCS3` is a **portable snapshot file format** used by
`mycelium-db`. It is not a NOAA standard, is not affiliated with NOAA or NGS,
and does not implement or redistribute the NOAA product. The name collision is
coincidental. There is no known byte-level magic collision: NOAA's MYCS3 is a
geodetic solution/product, not a snapshot container format.

If the human-facing name causes confusion, this project may disambiguate its
format in documentation or introduce a new container name. Existing bytes are
not silently reinterpreted. See [docs/FORMAT.md](docs/FORMAT.md).

### "Creadev.org"

**Creadev.org** is the canonical org identity for this project. Other entities
using "Creadev" in their names are unrelated unless they explicitly say
otherwise. The developer/maintainer is **dhaupin**.

### Vant

The optional Hypha continuity brain is stored as a **Vant horcrux**. Vant is a
separate MIT-licensed project. Mycelium does not claim affiliation with or
endorsement by Vant; the horcrux is a transport artifact for agent memory.

## Attribution etiquette

MIT already requires keeping the copyright and permission notice that ships
with the source. Beyond that, this is the preferred attribution:

> "This software includes mycelium-db, an open-source vector and key-value
> storage engine. mycelium-db is copyright Creadev.org and contributors and is
> licensed under MIT. See LICENSE."

## Fork etiquette

All of this is allowed under MIT: private forks, public rebranded forks,
commercial products, hosted services, and selling copies or support.

Requested for trademark hygiene, not as a license condition:

- Do not name a fork or wrapper "mycelium-db" or "Mycelium" as if it were this
  project. Say "Built with mycelium-db" instead.
- Do not imply endorsement by Creadev.org, dhaupin, NOAA, or any other entity.
- Do not use the NOAA or Mycelium Network names or marks to promote a fork.

## Academic citation

If this project contributes to research:

```text
mycelium-db (Version 0.3.0). Compact portable vector and key-value storage on
D4/E8 lattices. https://github.com/dhaupin/mycelium
```

## Disclosures

### Research preview

`mycelium-db` 0.3.0 is a research preview. APIs, file formats, defaults, and
performance characteristics may change. Do not assume production stability,
backward compatibility, or data durability without your own validation.

### Disclaimer of warranty

**THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED.** This includes, without limitation, no warranty of merchantability,
fitness for a particular purpose, title, non-infringement, accuracy, security,
or availability.

### Limitation of liability

**TO THE MAXIMUM EXTENT PERMITTED BY LAW, THE AUTHORS AND CONTRIBUTORS ARE NOT
LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
CONSEQUENTIAL DAMAGES**, including data loss, corruption, security breaches,
system damage, business interruption, or lost profits, arising from the use of
or inability to use the software.

### Security

This is not a security product and has not been independently audited. Snapshots
and sidecars can contain vectors, keys, payloads, and metadata. Encrypt or
access-control them according to your threat model. Do not store credentials in
snapshots, logs, brain files, or horcruxes.

### Data handling

If you process personal data with this software, you are responsible for
applicable privacy and data-protection obligations, including GDPR, CCPA, and
sector-specific rules. The project does not provide PII/PHI protection,
retention enforcement, or compliance certification.

### Portability and compatibility

Portable snapshots are designed to survive language boundaries, but no format is
promised stable before 1.0. Keep backups, verify checksums, and test restores.
Unknown codecs and unknown container versions fail closed by design.

### Benchmarks and receipts

Benchmark numbers in the repository and on the site are local receipts produced
by the recorded commands and hardware. They are not universal performance
claims, SLAs, or guarantees for your workload. A lane or index result is tied to
its corpus, split, seed, and configuration; do not transplant it to another
workload without measuring.

### Website content

The public site is informational. Marketing copy, benchmark tables, diagrams,
and roadmap statements are not an offer, a service commitment, or a warranty.
The MIT license in [LICENSE](LICENSE) governs use of the software; this document
does not add restrictions to that license. The site's privacy page describes
the current data handling, and third-party hosts and registries have their own
terms.

### External services and AI providers

If you connect this software to external services, model providers, registries,
or APIs, you are responsible for their terms, costs, rate limits, and data
policies. The project is not responsible for provider outages, API changes, or
data sent to third parties.

### AI-generated content

Some code, tests, documentation, design notes, and candidate codec styles may be
AI-assisted or AI-generated. They are reviewed as engineering artifacts, not as
legal or factual authorities. You are responsible for verifying anything you
rely on, including licenses and provenance of generated material.

### Autonomous agents

Agents can make unexpected decisions. If you let an agent commit, publish,
delete, or deploy, supervise it and set boundaries. The project is not
responsible for autonomous actions taken with your credentials or
infrastructure.

### Export compliance

The project is developed in the United States. You are responsible for
applicable export-control and sanctions rules in your jurisdiction. These
obligations come from law, not from this document.

### Third-party dependencies

Third-party dependencies have their own licenses and vulnerabilities. You are
responsible for auditing your dependency tree and complying with those licenses.

## Technical classification

| Category | Classification |
| --- | --- |
| Type | Embedded vector and key-value storage library |
| License | MIT ([LICENSE](LICENSE)) |
| Status | 0.3.0 research preview |
| Commercial use | Allowed under MIT |
| Target users | Developers building local, edge, browser, or serverless storage |
| Production ready | No; validate your own durability and security requirements |

This project is **not**: a managed database service, a security product, a
geodetic standard, a NOAA product, a carbon/emissions database, an ESG data
provider, or a compliance certification.

## Quick reference

| Action | Allowed? |
| --- | --- |
| Use in open-source or closed-source software | Yes |
| Fork privately or publicly | Yes |
| Build and sell commercial products | Yes |
| Offer a hosted service | Yes |
| Say "Built with mycelium-db" | Yes |
| Claim a fork is the official project | No |
| Imply NOAA, NGS, Mycelium Network, or Creadev.org endorsement | No |
| Use the software to attack systems you do not own | No |

## Contact

Open an issue at <https://github.com/dhaupin/mycelium/issues>. For a naming or
attribution concern, say which name and artifact you are asking about.
