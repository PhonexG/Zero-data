# 5 Whys: Root Cause Analysis

Consolidated root cause analysis of test data generation challenges, justifying the architectural decisions of **Zero-Data** (consolidated from `5_whys.drawio.svg`).

---

## Problem Statement

The inability to quickly and safely obtain large volumes of realistic test data without leaking confidential information or overloading compute resources.

---

## The 5 Whys Chain

| Step | Question (Why?) | Answer (Because) |
| :---: | --- | --- |
| **1st Why** | Why can't we simply copy a real production database for system testing? | Because doing so is prohibited by regulatory requirements (**GDPR**, **PCI-DSS**, **HIPAA**) and internal security policies due to the risk of leaking confidential Personally Identifiable Information (PII). |
| **2nd Why** | Why not use existing synthetic generation libraries (such as `Faker`) or custom scripts? | Standard generators process data slowly—in row-by-row loops—and often load the entire dataset into RAM, causing large-scale generations to terminate prematurely with **Out-Of-Memory (OOM)** errors. |
| **3rd Why** | Why not simply use AI / LLMs or GAN-based data generators? | Such solutions mostly require real data for training, demand significant compute resources, take a long time to deploy, and are prone to hallucinations—specifically distorting relational integrity and statistical properties. |
| **4th Why** | Why isn't it enough to fill a dataset or database with random words or numbers? | Testing and analytics require data that obeys statistical distribution laws (normal, exponential, Poisson, Gaussian copulas, etc.) and relational integrity; otherwise, DBMS query optimizers behave unnaturally and stress bugs fail to reproduce. |
| **5th Why** | Why are there few tools on the market that combine accuracy, speed, and low resource consumption? | Most products focus either on text imitation or complex machine learning, overlooking the **Zero-Data** approach—where mathematical distributions, vectorized batches, deterministic keys, and explicit rules suffice without real databases. |

---

## Root Cause

The lack of a lightweight **local-first** tool built on the **Zero-Data architecture** (mathematical distributions, vectorized streaming processing, deterministic keys, and explicit versioned rules instead of real databases and heavy ML).

---

## Corrective and Preventive Actions (CAPA) in `Zero-Data v2.0.0`

1. **CAPA #1 (Performance & Memory):** Vectorized column-wise generation (NumPy/SciPy) in memory-bounded batches (`export.batch_rows`), native Polars export, and independent `spawn` shards without central row IPC.
2. **CAPA #2 (Mathematical Accuracy & Relationality):** 15 statistical distributions, Gaussian copulas (`generators.marginals`), deterministic keys (`stable_seed` + `mix64`), and controlled anomalies (`null_probability`, `outlier_probability`).
3. **CAPA #3 (Consistent Text/LLM Scenarios Without Hallucinations):** Procedural DSL (`procedural/`) with explicit JSON rule packs, separation of visible facts from hidden state, and mandatory disk-level SQLite auditing (`audit_dataset`).
