# Every enclave deploy for this demo

Nothing in a receipt shows how many times the enclave ran, so this file lists every deploy made for
the demo, whatever its outcome. Each deploy ran OpenMined/syft-enclave-tinfoil v0.1.28 on Tinfoil
(AMD SEV-SNP). A job is counted when the enclave ran it: it was submitted, both owners approved it, it
ran and it wrote a signed receipt. Every job scored the same private question file (sha256
`f794fd7e9c7ce186...`, published in the benchmark repo). Times are UTC, December 2026.

The first 7 jobs (deploys 1 to 10) ran an earlier version of the job code. They are listed here with
their receipt sha256 and, where they were logged, their Rekor index, but their receipts are not
published. Receipts are published for every job that ran the published job code (deploys 12 to 16).

| # | Deploy sent | Purpose | Entry | Job | Receipt sha256 | Rekor logIndex |
|---|---|---|---|---|---|---|
| 1 | 10 Dec 17:43:48 | rehearsal | tinyllama-dbe-adapter | ran an earlier version of the job code; receipt not published | `ebe0a8810a5d6447699a67ebf9be5913d54950a0ac83747f0527299a3bf470f9` | not logged (see note 1) |
| 2 | 11 Dec 13:08:08 | witness trigger (see note 2) | none | none | none | none |
| 3 | 11 Dec 13:10:56 | rehearsal | tinyllama-dbe-adapter | ran an earlier version of the job code; receipt not published | `dbc4c993b737ec69f81a724d0878bb3cd5ff9fc6247e6d76a07ab3dc72ac2a3f` | 4395405243 (logged 14 Dec) |
| 4 | 11 Dec 15:32:14 | rehearsal | tinyllama-dbe-adapter | ran an earlier version of the job code; receipt not published | `cae9f6e6e7c07f508556230481e36d8f8161f90daa9e90221ceb30cff910ba66` | 4395409602 (logged 14 Dec) |
| 5 | 11 Dec 17:35:17 | result run | tinyllama-dbe-adapter | none: the attempt failed before a job was submitted (see note 4) | none | none |
| 6 | 11 Dec 17:53:07 | result run | tinyllama-dbe-adapter | ran an earlier version of the job code; receipt not published | `e8134bfa599f6af5f26e0f3c13df0fb3e6477b680aad5ac74f8e6ef9936b0c02` | 4350316880 |
| 7 | 11 Dec 18:06:46 | result run | tinyllama-base | none: the attempt failed before a job was submitted (see note 4) | none | none |
| 8 | 11 Dec 18:30:43 | result run | tinyllama-base | ran an earlier version of the job code; receipt not published | `659a87bac31c776f3b4325bdc5bff7dcd4746d8cfb6306a401025495d3221c2a` | 4350958586 |
| 9 | 11 Dec 18:46:23 | result run | qwen2.5-0.5b-instruct | ran an earlier version of the job code; receipt not published | `1c0241664d74cd1ec2a5095a09f408d2f8c2f6900ece59f47663a2bb5340614a` | 4351220248 |
| 10 | 11 Dec 19:00:31 | result run | qwen3-0.6b | ran an earlier version of the job code; receipt not published | `f3980b9e2b154fac4f706b00847be7251927c5074ca2a352d12408cd42ff3c15` | 4351408797 |
| 11 | 14 Dec 17:02:06 | rehearsal | tinyllama-dbe-adapter | none: the attempt failed before a job was submitted (see note 4) | none | none |
| 12 | 14 Dec 17:17:37 | rehearsal | tinyllama-dbe-adapter | ran | `3d309b82a98251c6829aa897c21b2143f00042ff65ff450c24d024f2db545e53` | 4403421764 |
| 13 | 14 Dec 17:30:49 | result run | tinyllama-dbe-adapter | ran | `b4971642c1be8a20d003bb9f18c6a1560dbab9df7556760225691a783a2ec64f` | 4403576834 |
| 14 | 14 Dec 17:43:19 | result run | tinyllama-base | ran | `59944d0f92144be31f97ce1cdd4e38c534ed7298f6e296a659026522876ea3e0` | 4403812952 |
| 15 | 14 Dec 17:57:25 | result run | qwen2.5-0.5b-instruct | ran | `22af6e133a6644df50cbdae647e0c8c3c45e2fc8cb28ce2ae277195658274898` | 4404061901 |
| 16 | 14 Dec 18:10:43 | result run | qwen3-0.6b | ran | `f31b152247c84f46614c0885f45130edc1757f273aea91052a9f80ce7bdf799b` | 4404272989 |

Totals: 16 deploys; 12 jobs (4 rehearsals, 8 result runs); 3 failed attempts; 1 witness trigger.
Receipts published: 5 (1 rehearsal, 4 result runs); not published: 7 (3 rehearsals, 4 result runs).

The 5 published receipts are in the results repo on the Hugging Face Hub, each with its Rekor entry.
The 4 result runs' receipts are under `receipts/<entry>/`, with their job folders in the benchmark
repo. The rehearsal's receipt is under `rehearsals/rehearsal-20261214/`, with its job folder as submitted
and approved (`job-as-approved/`, byte for byte the code its receipt records).

Only the 4 result runs go to the openclaims.global registry. The rehearsal receipt is published
so that every job that ran the published job code can be seen, but it isn't a claim we're making, and
the registry has no way to mark a receipt as a rehearsal. For the same reason it is kept off the
leaderboard and out of the Every Eval Ever records.

Notes:

1. The first rehearsal's receipt can never pass tinfoil's 7-day freshness check. The code freshness
   witness in its key binding was logged on 6 October, 65 days before the job ran, and tinfoil's limit
   is 7 days. Tinfoil had witnessed only the repository's Latest release (then v0.1.29), not v0.1.28.
   Every later deploy whose receipt counts first checked that v0.1.28 was the Latest release and had a
   recent witness. This receipt was not logged on Rekor: logging it would not make it pass that check.
2. A deploy with no owners and no job, made so that Tinfoil would log a new code witness for v0.1.28
   (logged 11 Dec 13:08:37). Every receipt after it carries that witness.
3. Deploys 1 and 3 ran a first version of the job code, and deploys 4 to 10 a second. The published
   version differs from the second in its comments and messages and in what the job prints to its log;
   its scoring, prompts and pins are the same.
4. All 3 failures happened while the owners were connecting, before any job existed: a Drive folder
   an owner needed was not yet findable (the enclave's in deploys 5 and 7, the model owner's in deploy
   11). Nothing ran and no receipt exists.
