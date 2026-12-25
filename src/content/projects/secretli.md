---
title: Secretli
description: "Share passwords, notes, and files through a link that opens once. Encrypted in your browser or on the command line, so the server never sees the content."
language: TypeScript
secondaryLanguage: Go
github: https://github.com/secretli
liveUrl: https://secretli.app
kind: Live
topics: [encryption, zero-knowledge, pake, post-quantum, react, golang, cli]
image: '../../assets/projects/secretli.png'
imageAlt: 'The Secretli web app: a text field to paste a secret, with expiry, one-time opening and an optional password'
---

## Why I Built This

At DeepL, we regularly received user documents to reproduce reported issues. People either uploaded them to the JIRA ticket, where they sat in plaintext for anyone with access, or used [magic-wormhole](https://magic-wormhole.readthedocs.io/) to send files directly between developers, which meant asking around who still had a copy on their machine.

I had previously built a tool inspired by the [1Password Security Whitepaper](https://1passwordstatic.com/files/security/1password-white-paper.pdf) for sharing text snippets securely. I repurposed it to also handle file uploads, so we could drop share links into JIRA tickets or Slack without exposing the actual data. Secrets self-delete after a configurable period: the internal version allowed up to a year, the public version caps at 7 days to limit data growth.

## How It Works

The entire encryption model rests on one value: a 32-byte random **share secret** that travels only in the link.

**Key derivation** uses two primitives, each for what it's good at:

- **HKDF-SHA512** expands the share secret into independent values, each with its own label: a **public ID** (the address the server files the secret under), a key and a token for the **metadata**, a key and a token for the **content**, and a salt for the password.
- **scrypt** handles the password, if there is one: the key and the token for the content then come from the password and that salt, so opening the content takes both the link and the password. The server counts wrong passwords and deletes the secret at the tenth.

**Encryption** uses **XChaCha20-Poly1305**. The list of files and the files themselves form one stream, which is cut into 64 KiB chunks. Each chunk is sealed on its own and bound to its secret and its position, so a bundle whose chunks were moved, duplicated, or cut off fails to open. Padding hides the exact size. Chunks are encrypted one at a time, so sharing a large file never takes all of it in memory.

**Sharing** works through the URL fragment. The link looks like `/s#<share secret>`, and the owner's link adds `!<deletion token>`, 32 random bytes that only the owner has. Browsers never send the `#` fragment to the server. This is the security boundary the whole model relies on. The recipient's browser re-derives the keys from the fragment, fetches the ciphertext, and decrypts it locally.

The server only ever sees the public ID, the tokens (and stores only their SHA-256 hashes), and ciphertext, so it can't decrypt what it stores. The whole format is written down as a [specification](https://github.com/secretli/format/blob/main/spec/FORMAT.md), with test vectors that both the Go and the TypeScript implementation must reproduce.

## Handing a Link Over With a Code

Typing a long link from one device into another is no fun. Instead, a link can travel as a short code like `7-acid-rocket`: a number that names the transfer, and two words drawn from the EFF's short word list.

The two devices run **CPace**, a password-authenticated key exchange, through the server's relay with the two words as the password. The sender hands the link over only once the receiver has proved it typed the same words. The relay sees public values and ciphertext; it never learns the words or the link. A code works once and for ten minutes, so someone guessing gets a single try at odds of about one in 1.7 million.

Next to CPace runs **ML-KEM-768**, a post-quantum key exchange. Whoever records a handover would have to break both to read the link later, so a quantum computer that breaks the first isn't enough.

It works between the web app and the command line in either direction.

## Features

- **Text and files:** up to 1 GiB; several files travel together in one encrypted bundle
- **Opens once:** by default; a secret can also stay until it expires
- **Password protection:** the content needs the password on top of the link
- **Configurable expiration:** from 5 minutes to 7 days
- **Handover with a code:** move a link to another device by typing a short code
- **Owner link:** deletes the secret, and tells you whether a reusable one has been opened, but never when
- **QR codes:** every link has one, and the Open page can scan one with the camera where the browser allows it
- **Installable:** add it to your home screen or dock; on Android, share text from any app straight into it
- **Command line:** the `secretli` command shares, opens, checks, and deletes secrets, and hands links over with codes; with `-c` it works through the clipboard and clears it again after 45 seconds

## Architecture

The project lives in its own [GitHub organization](https://github.com/secretli), with one repository per part: the **format** (specification, Go and TypeScript libraries, test vectors), the **server** (the API), the **web** app, the **cli**, and **e2e**, which tests them all together.

**Storage** is split by purpose: PostgreSQL holds the encrypted metadata, token hashes, and expiry, while encrypted bundles go to S3-compatible storage (Hetzner Object Storage).

**Cleanup** runs every minute and removes expired secrets, and one-time secrets that have been opened, from both. Afterwards the server answers as if the link had never existed.

**Authentication** is token-based with no user accounts. Each request carries the token for what it wants: to read the metadata, to open the content, or to delete. The server compares hashes in constant time to prevent timing attacks.

## Testing and Deployment

Each repository tests itself. The **e2e** repository puts the whole setup behind a gateway like production's and runs both clients through it, for every change to the server, the web app, or the command line.

Secretli runs on my self-hosted [k3s cluster](/projects/k8s-cluster/) on Hetzner, managed through GitOps with FluxCD. For the server and the web app, merging to `main` is the release: FluxCD picks up the new image, rolls it out, and once it's healthy a smoke test checks the live site. The browser does the encrypting, so that test also compares the web app that secretli.app delivers with the signed build.

## Tech Stack

- **Format:** Go and TypeScript, with test vectors that keep the two in step
- **Backend:** Go, Echo, PostgreSQL (pgx), S3-compatible storage
- **Frontend:** React, TypeScript, Vite, Tailwind CSS, served by nginx
- **Command line:** Go, cobra; `brew install secretli/tap/secretli`
- **Infrastructure:** k3s, FluxCD, CloudNativePG, Envoy Gateway, cert-manager, VictoriaMetrics
