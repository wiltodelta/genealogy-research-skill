# Isolated CA bundle for `gwar.mil.ru`

These two PEM certificates are the Russian Ministry of Digital Development (*Минцифры РФ*) Trusted Root CA and Sub CA, bundled solely so `scripts/gwar.py` can verify TLS connections to `https://gwar.mil.ru` in an isolated `ssl.SSLContext` without modifying the user's operating system trust store.

`scripts/gwar.py` pins this SSL context strictly to `gwar.mil.ru` and `*.gwar.mil.ru` hosts and blocks cross-host redirects.

## Pinned SHA-256 fingerprints

- `russian_trusted_root_ca.pem`: `aa800ef345422d6158c6fafe1c06c429dbda21c3df4bb1ccb45a920ec1111399`
- `russian_trusted_sub_ca.pem`: `6f9d829c8e6712444fce3624658d8788672849c5d5b7b53fd9cf7e83eac4193e`

Tests in `tests/test_gwar.py` verify these fingerprints against the bundled files.
