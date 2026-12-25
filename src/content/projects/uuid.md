---
title: uuid
description: "A Go library that adds to the standard library's uuid package: V5 and V8, strict parsing, timestamps, V7 keys for existing rows, and bulk generation."
language: Go
github: https://github.com/pscheid92/uuid
kind: Library
topics: [rfc9562, uuidv4, uuidv5, uuidv7, uuidv8]
---

## Why I Built This

I've used ULIDs for years because they're great for PostgreSQL: ordered tuple storage means index scans instead of bitmap scans. So when UUID v7 landed in [RFC 9562](https://www.rfc-editor.org/rfc/rfc9562), I was excited. Digging into the existing Go libraries, I found that [gofrs/uuid](https://github.com/gofrs/uuid) has a clean, modern API but uses Method 1 (random counter) for V7 monotonicity, while [google/uuid](https://github.com/google/uuid) uses Method 3 (sub-millisecond precision) but has an aging, backward-compatible codebase. I wanted to combine both: gofrs/uuid's clean design with google/uuid's Method 3 approach, and see how far I could push it with zero allocations, pooling, and batch generation.

Then Go 1.27 brought a [`uuid` package](https://pkg.go.dev/uuid) to the standard library. It generates V4 and V7, and parses and prints them. If that's all you need, use it. My library is now its companion and adds what it leaves out.

## What It Adds

- **V5 and V8:** an ID derived from a name, so the same name always gives the same ID, or one built from your own bits
- **Strict parsing:** `Parse` accepts only the standard hyphenated form, and names the position of a wrong character; `ParseLenient` also takes the URN, braced, and compact forms
- **Timestamps:** `Time` returns when a V7 was created, and `NewV7At` gives existing rows keys that sort by their creation time
- **Ordering you control:** every `Generator` keeps its own V7 sequence, which stays in order even when the clock steps back
- **Bulk generation:** batches, a `Pool`, and `FillV4`/`FillV7`, which write into a slice you already have

Both packages define `UUID` as `[16]byte`, so converting between them costs nothing.

## Quick Start

```go
import "github.com/pscheid92/uuid"

// Sorted by time, made for database keys
id := uuid.NewV7()
createdAt, ok := id.Time()

// A V7 key for a row that already exists
key := uuid.NewV7At(row.CreatedAt)

// The same name always gives the same UUID
tenant := uuid.NewV5(uuid.NamespaceDNS, "customer.example")

// Strict: only the standard form
id, err := uuid.Parse(r.PathValue("id"))
```

## Under the Hood

**V7 ordering** uses RFC 9562 Method 3: the 12-bit `rand_a` field holds sub-millisecond precision (steps of about 244 ns) rather than random data. When calls come faster than that, or the clock steps back, a counter continues from the last value, so the order always holds. The counter can run over into the next millisecond, so there's no hard cap on the generation rate.

**Bulk generation** saves calls to `crypto/rand`, which take up most of the time. A `Pool` fetches the random bytes for 256 UUIDs with one read, and a batch reads everything it needs at once. How much that gains depends on the platform: a batch of 100 V4 UUIDs is about 30 times as fast as 100 single calls on macOS, but only about twice as fast on Linux, where a small read costs much less.

**Parsing** looks up hex digits in a 256-byte table instead of comparing characters, and allocates nothing.

## Performance

Speed isn't a reason to choose this library over the standard one. A single UUID takes just as long in both, because both spend that time in `crypto/rand`, and neither allocates memory for it. The [README](https://github.com/pscheid92/uuid#performance) has benchmarks for macOS and Linux, with google/uuid and gofrs/uuid next to them.

## Tech Stack

- **Language:** Go 1.27+
- **Dependencies:** none (standard library only)
- **Distribution:** `go get github.com/pscheid92/uuid`
