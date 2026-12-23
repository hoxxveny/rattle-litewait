# Security

## Read this first

- Upstream says Rattle "is not security audited, so it should not be used for deployment or verification of
  untrusted or malicious code". Everything here inherits that.
- **A bundle is trusted code.** It contains a compiler binary and, in the proofs bundle, the standard library's
  prechecked proofs. Upstream's threat model says that if you take prechecked proofs, "you also trust whatever
  produced them". Only use bundles whose SHA-256 you can match against a builder you trust, ideally against two
  independent builders.
- **Unproved builds** (`rattle-litewait build`, `run-native`) make no guarantees. Upstream: "even safe code can
  corrupt memory". Don't run code you don't trust this way.
- **Rattle Studio** runs user code on servers. Read [`studio/docs/SECURITY.md`](studio/docs/SECURITY.md)
  before opening it to anyone. It needs Firecracker microVMs and an outside security review before public use.

## Reporting a problem

Please report security problems privately through GitHub's "Report a vulnerability" button on this
repository's Security tab, not in a public issue. Include what you ran, what happened and how to reproduce it.

Problems in Rattle itself belong upstream (https://github.com/anthropics/rattle). Upstream says it is not
maintained, so we will also note known upstream issues here.
