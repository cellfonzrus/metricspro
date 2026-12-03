// THE ONE WAY A PAGE LEARNS WHAT THIS TENANT UPLOADS (owner 2026-12-03, index §COMMCALC-97).
//
// `GET /commcalc/setup-documents` (backend setup_documents.payload) carries, for the signed-in
// tenant and org-scoped by the api client:
//   · `catalog`   — EVERY document this tenant uploads, required or not, in the registry's own
//                   order, each with the layman's "what's in it", where to download it, how often it
//                   is due, whether it has ever arrived, and a link that is always a real page;
//   · `withheld`  — what the tenant's own declaration hid, each with the gate's reason in words;
//   · `documents` — the REQUIRED subset the setup gate is computed from (unchanged, older callers).
//
// It is the SAME body the setup wizard reads and the same projection the super-admin readiness board
// reads, so "which reports must this tenant upload" has one answer on the first day and on every day
// after it. The route-vs-link question is the frontend's own and lives in
// commcalc/_lib/uploadCatalog.ts; nothing here keeps a list of documents, carriers or tables.
//
// HONEST BEFORE IT LOADS: `loaded` is false until the body arrives and a surface lists nothing until
// then; a failed read leaves `error` set and the surface says so rather than claiming the tenant has
// nothing to upload (design §7: show less and say why).
import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '@/lib/client'
import type { CatalogDoc, WithheldDoc } from '@/app/(platform)/commcalc/_lib/uploadCatalog'

export type UploadCatalogPayload = {
  company?: string
  documents?: CatalogDoc[]
  catalog?: CatalogDoc[]
  withheld?: WithheldDoc[]
  wizard_path?: string
  intake_path?: string
  uses_carriers?: boolean
  ready?: boolean
}

export function useUploadCatalog() {
  const [payload, setPayload] = useState<UploadCatalogPayload | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loaded, setLoaded] = useState(false)
  const reload = useCallback(() => {
    api('/api/v1/commcalc/setup-documents')
      .then((p: UploadCatalogPayload) => { setPayload(p); setError(null) })
      .catch((e: unknown) => { setPayload(null); setError((e as Error)?.message || 'could not read what this company uploads') })
      .finally(() => setLoaded(true))
  }, [])
  useEffect(() => { reload() }, [reload])
  // A deployment that predates the catalog answers only `documents` (the required subset). Falling
  // back to it is narrower than the catalog and never wider, which is the safe direction — and the
  // surface still says how many it is listing, so a short list is visible rather than silent.
  const documents = useMemo(() => payload?.catalog || payload?.documents || [], [payload])
  return {
    payload, loaded, error, reload, documents,
    withheld: payload?.withheld || [],
    company: payload?.company || '',
    intakePath: payload?.intake_path || '/onboarding/intake',
    wizardPath: payload?.wizard_path || '/commcalc/upload/wizard',
  }
}
