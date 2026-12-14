- **Only as good as the job review.** A receipt records the job code both owners approved, the data and
  model it used, and the score. It doesn't show that the code behaved, so read the job's code in
  `job-as-approved/`. No deploy ran more than one job.
- **Stand-ins.** Textbook-level biology questions stand in for a sensitive benchmark, and a public adapter
  stands in for a private model. The scores say nothing about biology risk.
- **Every job is listed.** Nothing in a receipt shows how many runs happened, so `RUN-LOG.md` lists every
  deploy and every job, and receipts are published for every job that ran the published job code.
  OpenMined held both approvals and ran the enclave, so that count rests on OpenMined's word. With
  independent owners, each would see every job, because the enclave runs none without both owners'
  approval.
- **Checkable while its trust roots hold.** Checking a receipt trusts AMD's keys, Sigstore, Rekor and
  tinfoil 0.16.0 as pinned. A receipt stays checkable only while Tinfoil's verifier keeps trusting the
  source of its platform endorsements.
