---
permalink: publish-connectors/
layout: default
title: Connectors, one per registry
description: A publish endpoint is a descriptor, not a fork of the lane - the vant connector model applied to releases.
version: 0.5.2
---

# Connectors, one per registry

Paths under `lib/` below are inside the installed `coreforge` package (`node_modules/coreforge/lib/`).

**What this page describes.** The registry itself (`lib/publish/`, with `npm`, `pypi`, `crates`, and `docker` described), the two laws it enforces, the lane gate that requires a connector for every registry a tree publishes to, and the publish/release split described in [publish and release](/mycelium/release-lanes/). Also shipped: the `--pypi`, `--crates`, and `--docker` verify legs in `lib/verify-release.cjs`, so each connector's proof is real rather than declared, and `lib/gates/check-version-census.cjs`, which derives one version across `package.json`, `pyproject.toml`, and `Cargo.toml` and refuses a disagreement by name (a tree with one manifest says SKIP). Also shipped: the renderer. `lib/publish/render.cjs` composes the lane from a declared set, and its acceptance test reproduces the stamped adopter copy byte for byte, so any later drift is a bug in the render rather than in the change. `sync` writes the lane, and the shell dogfoods it: the shell's own lane is rendered from its release declaration, and mycelium's `site.config.js` declares `['npm', 'pypi', 'pypi:native', 'crates']` to render its four-publisher `publish.yml`. Two guards keep it honest - `sync` renders the shell's own lane (a stamped site's comes from `create`/`stamp` off the adopter template, and `publish declare` re-renders it in a tree) and it only rewrites a lane file that already exists, so a tree that never asked for a lane never grows one. The `pypi`, `crates`, and `docker` job fragments ship too, so a tree can declare all four and get a publish job per registry. Every publisher's proof is mandatory: the PyPI, native-wheel, and crates jobs run their verify legs in their own jobs, and npm and the GitHub release are proved in `verify`. A lane that can publish to PyPI without checking what PyPI serves would break the law the registry states; each proof polls its index, because all three registries serve a version before the API that answers for it catches up. Two rules came out of writing them: `npm` must be declared first (the tag-equals-version gate lives in its job), and the release job attaches every artifact it finds rather than one hard-coded tarball, so it does not care how many publishers ran. The adopter flavor ships too: `pypi.adopter.yml`, `crates.adopter.yml` and `docker.adopter.yml` are the shell fragments with `npx --no-install coreforge verify-release` in place of the in-repo script, and a test pins that they stay exactly that. The stamped lane is generated as well - `npm run template` writes `templates/adopter/.github/workflows/publish.yml` from the same renderer, so the two cannot disagree. The 0.x refusal is now a declaration (`release.refuseZero`, off by default): it was a family policy for one lane, not a safety property, and most projects start at 0.x. Three things the mycelium dry run forced, all shipped: a publisher entry may carry a distribution (`pypi:native`), and a tree can own that distribution's fragment at `lib/publish/lane/jobs/<id>.<dist>.<flavor>.yml` - a maturin wheel is not a `python -m build` wheel, and the shell cannot know every build system. A crate is selected by package (`release.cratesPackage`) and its name and version come from `cargo metadata`, so a workspace member that inherits `[workspace.package]` resolves instead of being read as an empty root manifest. And `coreforge publish declare --publishes ...` is the adopter's door: it renders the lane for a tree already on the shell, without `create` and without a new project. The adopter lane carries no identity token at all now (the release title is the repo name), so declaring needs no fill. A fourth thing the dry run forced: a step that PROVES a registry serves the bytes cannot be recognised by a verb, because its command belongs to the tree, so a fragment marks it `x-proof: true` and the renderer composes the dry-run guard and strips the marker - `pypi` and `crates` carry it on their proof steps, and a tree-owned distribution marks its own. A publish CREDENTIAL counts as a publish step: `crates-io-auth-action` only exists to mint the token `cargo publish` spends, and fetching one in a dry run fails outright when the job does not declare the trusted-publishing environment.

`create --publishes pypi,crates` closes the loop when the target tree already has the matching `pyproject.toml` and `Cargo.toml`: it writes the declaration into the new tree's `site.config.js` and renders that tree's lane in the same step, so a stamped project cannot claim a registry its lane does not publish to. Without those manifests, `create` refuses the registry and names the manifest to add. The flag refuses an uncurated registry by name, and `npm` is always first because the gate lives there. The contract below is what those implement; see [publish and release](/mycelium/release-lanes/).

A registry is not a special case of npm. It has its own version file, its own artifacts, its own publish command, its own notion of a trusted publisher, and its own digest to compare against. The shell's answer is the same one vant uses for transports: a connector that speaks one protocol, an adapter that shapes the tree's data for it, and one door that composes them.

## The contract

One module per registry at `lib/publish/<id>.cjs`, exporting a descriptor:

- `id` and `registry` - the four ids are `npm`, `pypi`, `crates` and `docker`, and `registry` is the index's own name for it (`crates.io`, `docker.io`).
- `version(tree)` - where this ecosystem keeps its version, read from the source rather than a copied number.
- `artifacts(tree)` - what the lane builds or expects: an npm tarball; an sdist plus wheels; a `.crate`.
- `publish` - the steps that push to the registry. OIDC only, idempotent, and the tree's own checks must run before it can mint anything.
- `verify` - the leg that proves the registry serves the bytes this commit built: local digest against the registry's published digest, plus completeness of the version's file set.
- `trustedPublisher` - what a human registers on the registry's side, and against which workflow filename and environment.
- `credentials` - only for a registry that cannot do OIDC: `{ kind: 'stored', names: [...], why, human }`. Absent means OIDC, which is every connector but one.

Trusted publishing is the price of admission, and there is exactly one registry in the family that cannot pay it: Docker Hub has no OIDC flow, so an image push authenticates with an account and an access token. The law is not bent quietly for it - the connector declares the credential by name (`DOCKERHUB_USERNAME`, `DOCKERHUB_TOKEN`), says why, and `check-release-lane` refuses a lane that reads any secret no connector declares. So the honest statement of the rule is: a stored credential is a declaration, not a shortcut, and the shell allows exactly the ones its connectors name. Everything else is refused at render time.

## Composing the lane

`site.config.js` declares the set, and the lane is rendered from it:

```js
release: {
  publishers: ['npm', 'pypi'],   // npm is the default; the rest are opt-in
}
```

`coreforge sync` renders `publish.yml` from the declared connectors the way it renders the theme surfaces, so the lane is a generated file with `sync --check` proving it current and the pins-never-float guard holding every Action SHA. `coreforge create --publishes npm,pypi,crates` writes the declaration when the target has the matching manifests.

The rendered lane keeps one stage per role: a `publish` job for the first connector and `publish-<id>` for each one after it (a three-registry tree renders `publish`, `publish-pypi`, `publish-crates`; a qualified entry adds its distribution, as in `publish-pypi-native`), one `release` job for the GitHub mirror, and one `verify` job for npm and the GitHub release truth. The other publishers prove their own bytes in their own jobs.

## Adding a language's OIDC flow

Take Maven Central as the worked example, since its trusted publishing is OIDC and its artifacts are not npm's. A connector for it lands in the shell (`lib/publish/maven.cjs`) and declares:

- `version` reads the version from `pom.xml` (or `gradle.properties`), and the lane refuses a cut when it disagrees with the tag.
- `artifacts` names the jar and its sources jar, built by the tree's own build step.
- `publish` calls the Central Portal publishing action with the OIDC token, idempotent against the version already being served.
- `verify` fetches the version's published digest from the Central API and compares it with the local artifact, and refuses a version whose file set is incomplete.
- `trustedPublisher` records the namespace and the workflow filename a human registers at central.sonatype.com.

None of that touches the lane's stages, the release object, or another connector. That is the whole test of the design: a new ecosystem is a new module and a new declaration, not a new workflow shape. An id the registry does not carry is refused at render time with the list it knows - `maven: no connector in lib/publish (known: npm, pypi, crates, docker)` - so a typo in a publisher set names itself. The connector is the shell's: a `publish/maven.cjs` in your own tree is not loaded, and the lane gate names that file when it finds one, because nothing here requires adopter code.

## Docker Hub, the one stored credential

`release: { publishers: ['npm', 'docker'] }` renders a second job that builds the image, pushes the version tag and `:latest`, and records the manifest digest the registry minted. Three things are worth knowing before you declare it:

- **The image is `<namespace>/<package name>`.** The repository name comes from the tree's own `package.json` (scope stripped) and the namespace from `DOCKERHUB_ORG` when that repository variable is set, otherwise from the account the token belongs to - so there is no image coordinate in a config to drift from the package.
- **The digest is the identity, not the tag.** A tag is a mutable pointer; the job uploads `image-digest.txt` (what the release attaches) and its proof runs `coreforge verify-release --docker <image> --version <tag> --digest <sha256:...>`, which reads the `Docker-Content-Digest` the registry serves *now* and refuses a value the cut did not push. A repointed tag is a cut that shipped something else, and it fails here rather than in a user's `docker pull`.
- **The secrets are the price.** Set `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` (an access token with read/write on the repository) as repository secrets. They are the only stored credential the shell permits, and the lane fails closed by name when either is missing - before it builds anything.

A dry run still builds the image (under a local `dry-run/` name) and never logs in, pushes, or proves, because the point of a dry run is the build.

## Where the model comes from

vant, the agent OS the shell's door is shaped after, separates transports (connectors) from the shape conversion that sits on top of them (adapters) and exposes one entry point. Releases have the same anatomy: the registry is the transport, the tree's manifests are the shape, and the lane is the door. Keeping the descriptor small is what makes a fourth or fifth ecosystem cheap to add - and keeping the verify leg mandatory is what keeps adding them safe.

A rendered lane dispatches in three modes: `publish` (a registry cut), `dry-run` (build and check every declared registry, publish nothing), and `verify-only` (re-run the trust ladder against what is already served). A fragment marks its publish step with `inputs.mode != 'dry-run'`; the renderer composes that with whatever condition the step already carries.
