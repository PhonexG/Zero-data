# Stakeholders, RACI Matrix, and Communication Plan (`Zero-Data v2.0.0`)

This document consolidates the stakeholder register, RACI matrix, Power/Interest Grid, and communication plan of the **Data_Forge** team for the **Zero-Data** project (**v2.0.0**).

---

## 1. General Information

| Parameter | Value |
| --- | --- |
| **Project** | Zero-Data |
| **Version** | `v2.0.0` (Python `>=3.11` `src/zero_data/` + Flutter Web/Linux `apps/zero_data/`) |
| **Team** | Data_Forge |
| **Sponsor / Customer** | Department of Artificial Intelligence Systems (AI), Lviv Polytechnic National University |
| **Project Manager** | Oleksandr Oleksandrovych Honcharuk |

---

## 2. Stakeholder Register

| Name | Category | Organization | Role | Communication Channel | Frequency | Location | Power | Interest | Approach |
| --- | --- | --- | --- | --- | --- | --- | :---: | :---: | --- |
| **Nataliia Ivanivna Boiko** | External / Primary | AI Dept. (LPNU) | Academic Advisor / Lecturer | Telegram | Twice a week | Lviv, Ukraine (UTC+2) | Low | High | Keep Informed |
| **Petro Andriiovych Telishevskyi** | External / Primary | AI Dept. (LPNU) | Academic Advisor / Lecturer | Telegram | Once a week | Lviv, Ukraine (UTC+2) | Low | High | Keep Informed |
| **Oleksandr Oleksandrovych Honcharuk** | Internal / Primary | Data_Forge | PM / Business Analyst / DevOps | Team Chat / GitHub | Daily | Lviv, Ukraine (UTC+2) | High | High | Key Player / Manage Closely |
| **Denys Olehovych Yuzych** | Internal / Primary | Data_Forge | Developer / Solution Architect / Communicator | Team Chat / GitHub | Daily | Lviv, Ukraine (UTC+2) | High | High | Key Player / Manage Closely |
| **Taras Tarasovych Kapliuk** | Internal / Primary | Data_Forge | Backend & API Engineer / QA | Team Chat / GitHub | Daily | Lviv, Ukraine (UTC+2) | Low | High | Key Player / Keep Informed |
| **Oleksandr Tarasovych Lupii** | Internal / Primary | Data_Forge | Frontend Engineer (Flutter) / QA | Team Chat / GitHub | Daily | Lviv, Ukraine (UTC+2) | Low | Low | Key Player / Monitor & Support |

---

## 3. RACI Matrix

**Legend:** `R` — Responsible, `A` — Accountable, `C` — Consulted, `I` — Informed.

| Phase | Activity | Project Executive (AI Dept.) | Project Manager | Developer | Solution Architect | DevOps | Backend | Frontend (Flutter) | QA | Communicator | Business Analyst |
| --- | --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Initiation** | Project proposal submission | A | R | I | C | I | C | I | C | R | R |
| **Initiation** | Solution & architecture research | I | C | C | A/R | C | C | C | I | I | C |
| **Initiation** | Business case development | C | R | — | I | — | — | — | — | I | A/R |
| **Planning** | Creating Project Charter | C | A/R | I | C | I | I | I | — | I | C |
| **Planning** | Schedule & milestone planning | I | A/R | C | C | C | C | C | C | C | C |
| **Execution** | Module development (`src/zero_data/`, `apps/zero_data/`) | — | A | R | R | R | R | R | C | I | — |
| **Execution** | Status report preparation | I | R | — | — | — | — | — | R | A | C |
| **Control** | Change Management | A/R | C | — | C | — | — | — | — | I | R |
| **Close** | Documenting Lessons Learned | — | A | — | C | — | — | — | — | R | I |
| **Close** | Final closure report preparation | C | C | — | — | — | — | — | A | R | C |

---

## 4. Power / Interest Grid

| Quadrant | Strategy | Roles / Stakeholders |
| --- | --- | --- |
| **High Power / High Interest** | **Engage / Manage Closely** | Project Manager, Solution Architect, Business Analyst |
| **High Power / Low Interest** | **Keep Satisfied** | Project Executive (Department leadership), Customer |
| **Low Power / High Interest** | **Keep Informed** | Academic Advisors (N.I. Boiko, P.A. Telishevskyi), Backend & API Engineer, QA, Communicator |
| **Low Power / Low Interest** | **Monitor** | Frontend Engineer, DevOps (within routine infrastructure tasks) |

---

## 5. Communication Plan

| Activity / Event | Target Audience | Purpose | Channel | Frequency | Owner | Artifact / Outcome |
| --- | --- | --- | --- | --- | --- | --- |
| **Daily Team Standup** | Development team (`Data_Forge`) | Daily sync on tasks and blockers | Team Chat / GitHub Issues | Daily (Mon–Fri) | Project Manager | Updated sprint backlog |
| **Weekly Stakeholder Report** | Customers / advisors (AI Dept.) | Review of progress, milestones, risks, and quality metrics | In-person/online meeting, Telegram | Weekly (Friday) | Project Manager | Status report |
| **Sprint / Milestone Demo** | Advisors, Project Executive | Demonstration of implemented v2.0.0 capabilities (`./zero-data`, Flutter, DSL) | In-person/online demo | Bi-weekly / per milestone | Solution Architect / PM | Feedback and sign-off |
| **Operational Alerts & Decisions** | Entire team | Rapid resolution of CI incidents, regressions, and architectural questions | GitHub PR / team chat | Ad-hoc | Solution Architect / Tech Lead | Decision log / PR review |
