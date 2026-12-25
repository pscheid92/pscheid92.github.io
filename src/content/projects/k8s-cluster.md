---
title: k8s Cluster
description: "A three-node Kubernetes cluster on Hetzner that runs this site, Secretli, and my other live projects. Built on k3s and managed through Git with FluxCD."
language: YAML
kind: Infrastructure
topics: [kubernetes, k3s, fluxcd, gitops, envoy-gateway, cert-manager, cloudnativepg, object-storage]
image: '../../assets/projects/k8s-cluster.svg'
imageAlt: 'Overview of the cluster: FluxCD applies the GitHub repository and new images from GHCR; Envoy Gateway takes visitors to the apps; backups go to object storage; monitoring stays in the cluster and sends alerts to my phone'
imageIsLineArt: true
---

## Why I Built This

I've worked with Kubernetes at nearly every employer and wanted to understand it more deeply: not just as a user deploying workloads, but as the person responsible for the full stack: networking, TLS, database operators, object storage, GitOps, observability. Running my own cluster on Hetzner with k3s gives me that, and FluxCD means every change is a git commit.

## How It Works

The cluster hosts my live projects on three Hetzner nodes. Everything in it is declared in a Git repository and reconciled by FluxCD.

Every component and every app has a Flux Kustomization of its own, which names what it depends on. Flux waits until those parts are healthy before it goes on: the gateway comes before an app's route, the database operator before an app's database. Adding an app takes a directory with a Deployment, Service, and HTTPRoute, a Kustomization that points to it, and a push to `main`.

New releases roll out the same way: FluxCD watches GitHub Container Registry for new image tags, updates the manifests, and commits back to the repo.

## Key Design Decisions

- **k3s over vanilla Kubernetes:** lightweight single-binary distribution. Ships with containerd and CoreDNS and runs the whole control plane in one process.
- **3-node HA:** all nodes run as control-plane with etcd, providing redundancy for both the control plane and workloads.
- **Gateway API over Ingress:** the newer, more expressive routing standard. Envoy Gateway implements it natively and terminates TLS.
- **Operators over manual management:** CloudNativePG handles the lifecycle of PostgreSQL, including automated failover, so I don't manage stateful workloads by hand.
- **Per-app databases:** each app gets its own PostgreSQL cluster with dedicated credentials and storage instead of sharing one database server.
- **Managed object storage over self-hosted:** the cluster used to run SeaweedFS for S3. For one small bucket that meant ten pods to operate, and it kept each object on a single node. Hetzner Object Storage now holds the app files, outside the cluster.
- **Point-in-time recovery for databases:** CloudNativePG's Barman Cloud plugin streams PostgreSQL's WAL to object storage in a second Hetzner location and takes a nightly base backup, so a database can go back to any moment its backups cover. Restores are drilled, not assumed.
- **SOPS over external secret stores:** secrets live in the same Git repo as everything else, encrypted with age keys. Simple, auditable, no extra infrastructure.
- **DNS-01 for wildcard certificates:** Let's Encrypt doesn't issue wildcards (`*.k.patrickscheid.de`) over HTTP-01, so cert-manager answers DNS-01 challenges in Cloudflare's DNS.
- **Date-based image tags:** images are tagged `YYYYMMDD-HHMMSS-<sha>` instead of `latest` or semver. Alphabetical ordering means FluxCD can auto-detect the newest image without complex version parsing.
- **Monitoring in the cluster:** vmagent scrapes every target into VictoriaMetrics, an OpenTelemetry Collector writes logs and traces to VictoriaLogs and VictoriaTraces, and vmalert reports problems to my phone through ntfy. Nothing about the apps or their visitors leaves the cluster for it.

## Tech Stack

- **Platform:** k3s on Hetzner
- **GitOps:** FluxCD
- **Networking:** Envoy Gateway, cert-manager (Let's Encrypt + Cloudflare)
- **Data:** CloudNativePG with Barman Cloud backups, Hetzner Object Storage
- **Observability:** VictoriaMetrics, VictoriaLogs and VictoriaTraces, OpenTelemetry Collector, Grafana, vmalert → ntfy
- **Secrets:** SOPS with age encryption
