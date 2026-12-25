---
title: AgeSharp
description: "A C# library for the age file encryption format, interoperable with age, rage, and other age-compatible tools. Available on NuGet as a preview."
language: "C#"
github: https://github.com/pscheid92/AgeSharp
kind: Library
topics: [cryptography, age-encryption, nuget, x25519, post-quantum, dotnet]
---

## Why I Built This

While setting up [SOPS](/projects/k8s-cluster/) for my Kubernetes cluster, I discovered [age](https://age-encryption.org), a modern file encryption tool designed by Filippo Valsorda as a simpler replacement for PGP. I liked the simplicity and flexibility of the format and started thinking about applications at work. The problem: our main backend language at DeepL was C#, and there was no age implementation for .NET. So I built one.

## How It Works

age splits encryption into two layers: **key wrapping** and **payload encryption**.

**Key wrapping** generates a random 16-byte file key, then wraps it independently for each recipient using their specific scheme: X25519 Diffie-Hellman for public keys, scrypt for passphrases, converted Ed25519 or RSA-OAEP for SSH keys, or the X-Wing hybrid KEM for post-quantum recipients. Every scheme but RSA derives a wrapping key and encrypts the file key with ChaCha20-Poly1305.

**Payload encryption** derives a payload key from the file key via HKDF-SHA256 with a random 16-byte nonce. The plaintext is encrypted in **64 KiB chunks** using ChaCha20-Poly1305, each with a counter-based nonce and a final-chunk flag. This enables streaming without buffering the entire file: both `EncryptReader` and `DecryptReader` process data lazily on `Read()`.

The **header** ties it together: all recipient stanzas followed by an HMAC-SHA256 MAC over the header bytes, keyed from the file key. Tampering with any stanza invalidates the MAC.

File keys, shared secrets, and wrapping keys are zeroed from memory after use.

## Features

- **All standard recipient types:** X25519, scrypt/passphrase, SSH-Ed25519, SSH-RSA
- **Post-quantum:** ML-KEM-768-X25519 hybrid encryption
- **Encrypt to multiple recipients**
- **Plugin protocol:** interoperates with `age-plugin-*` binaries
- **Encrypted identity files** (passphrase-protected)
- **ASCII armor support**
- **Pull-based streaming** (`EncryptReader` / `DecryptReader`): lazy chunk-by-chunk processing
- **Random-access decryption** (`AgeRandomAccess`): seek into encrypted files without reading the whole thing
- **Detached header APIs:** store header and payload separately
- **Header inspection** without decryption
- **Interop-tested** against `age` (Go) and `rage` (Rust), encrypting and decrypting in both directions

The repository compares AgeSharp with `age` and `rage` [feature by feature](https://github.com/pscheid92/AgeSharp/blob/main/docs/FEATURE_COMPARISON.md), including what it still lacks.

## Usage

This sample fits 0.2.0-preview.7, the newest preview on NuGet. The README on GitHub already describes the next version.

```csharp
using Age;
using Age.Recipients;

// Generate a key pair
using var identity = X25519Identity.Generate();
var recipient = identity.Recipient;

// Encrypt
using var input = new MemoryStream("Hello, age!"u8.ToArray());
using var encrypted = new MemoryStream();
AgeEncrypt.Encrypt(input, encrypted, recipient);

// Decrypt
encrypted.Position = 0;
using var decrypted = new MemoryStream();
AgeEncrypt.Decrypt(encrypted, decrypted, identity);
```

## Performance

On an Apple M2, AgeSharp encrypts and decrypts about 500 MB per second, measured with 1 MB of data. Streams are processed chunk by chunk, so memory use stays the same however large the file is. The repository has [all benchmarks](https://github.com/pscheid92/AgeSharp/blob/main/docs/BENCHMARKS.md).

## Tech Stack

- **Language:** C# / .NET 10
- **Cryptography:** BouncyCastle.Cryptography (X25519, ML-KEM-768, scrypt, HKDF), .NET's own ChaCha20-Poly1305 where the platform has it, and SSH.NET for passphrase-protected SSH keys
- **Distribution:** NuGet package, currently in preview
