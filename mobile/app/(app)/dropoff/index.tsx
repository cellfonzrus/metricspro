import React, { useMemo, useState } from 'react'
import { Alert, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native'
import { Image } from 'expo-image'
import * as ImagePicker from 'expo-image-picker'
import * as Print from 'expo-print'
import { useQuery } from '@tanstack/react-query'

import { getProfiles, makeBarcode, readLabel, type BarcodeResponse, type Reading } from '@/api/dropoff'
import { reasonText, PHOTO_STEPS } from '@/lib/dropoff-copy'
import { ambiguousIndexes, printableRefusal, printHtml, provenanceLine } from '@/lib/dropoff-reading'
import { Body, Button, Card, H1, H2, Input, Screen } from '@/components/ui'
import { OfflineBanner } from '@/components/OfflineBanner'
import { colors, font, radius, spacing } from '@/theme'

// ── BARCODE RESCUE, ON THE PHONE (index §STOREOPS-12, §CORE-96) ──────────────────────────────────
//
// A customer brings a return, the printer produces a carrier label, and at the end of the day every
// package is consolidated by scanning that label's reference barcode. When the barcode will not
// scan, the package stays in the back room and is never sent back. The reference is still printed on
// the label the whole time, so: photograph it, let the platform read it, CONFIRM it, print a fresh
// code.
//
// WHY THIS SCREEN EXISTS AT ALL (owner, 2026-12-16: *"nylogistics barcode rscue is not on the app …
// it is on teh desktop not on teh ios ap or android"*). The web page has carried a note since
// 2026-11-20 saying the person who does this is a rep "on a phone, standing at the counter, with the
// package in one hand" — and the phone was the one device that did not have it. The camera is here.
//
// THE SCREEN'S ONE JOB BEYOND TAKING THE PHOTO is to make the person LOOK before printing. A
// reference read off printed characters can be wrong by one character, and a wrong reference prints
// a barcode that scans perfectly into the WRONG record — worse than the package sitting on the
// shelf. So a text read arrives with its confusable characters marked and the button says what it is
// about to commit to. A DECODED barcode is not treated that way, because the bars carry their own
// check symbol: it is a fact, not a reading. Which of the two this is, and whether a person must
// confirm it, is the SERVER's answer (`confirm_required` on the reading) — this screen renders it
// and never forms its own.
//
// NOTHING HERE DECIDES WHO MAY BE HERE. `backend/app/core/rep_surface.py` is the declaration and the
// API middleware refuses on it; the tenant's declared business type places the surface (mig 1136).
// The home grid reads both through `lib/module-visibility`, so this file holds no role name, no
// tenant name and no page list.
//
// ONE PACKAGE AT A TIME, deliberately, where the web takes up to 25. A phone is used standing up with
// a package in the other hand, and the thing that goes wrong on a phone is a photo taken at an angle
// under a ceiling light — which is per-photo, visible immediately, and retaken immediately. A batch
// hides that until the end. The web keeps the batch for a desk with a pile of stranded packages.

type Phase = 'shoot' | 'confirm' | 'printed'

export default function DropoffRescue() {
  const [phase, setPhase] = useState<Phase>('shoot')
  const [busy, setBusy] = useState<'read' | 'print' | null>(null)
  const [preview, setPreview] = useState<string | null>(null)
  const [photoName, setPhotoName] = useState<string>('')
  const [reading, setReading] = useState<Reading | null>(null)
  const [reason, setReason] = useState<string>('')
  const [reference, setReference] = useState<string>('')
  const [made, setMade] = useState<BarcodeResponse | null>(null)

  // The tenant's own declared label types, straight from the server. Read-only, and its absence is
  // never fatal: decoding the bars needs no declaration and typing a reference by hand always works.
  const profiles = useQuery({ queryKey: ['dropoff', 'profiles'], queryFn: getProfiles })

  const marks = useMemo(() => ambiguousIndexes(reading), [reading])
  const edited = !!reading?.reference && reading.reference !== reference.trim()

  const reset = () => {
    setPhase('shoot'); setPreview(null); setPhotoName(''); setReading(null)
    setReason(''); setReference(''); setMade(null)
  }

  const shoot = async (from: 'camera' | 'library') => {
    const perm =
      from === 'camera'
        ? await ImagePicker.requestCameraPermissionsAsync()
        : await ImagePicker.requestMediaLibraryPermissionsAsync()
    if (!perm.granted) {
      Alert.alert(
        from === 'camera' ? 'Camera permission needed' : 'Photos permission needed',
        'Enable it in Settings to photograph a label.',
      )
      return
    }
    // quality 0.8, not the 0.5/0.6 the receipt importer uses: this photo is measured BAR BY BAR, and
    // compression smears the narrow bars into each other, which is the difference between a decoded
    // fact and a reading somebody has to check by eye.
    const opts: ImagePicker.ImagePickerOptions = { base64: true, quality: 0.8, mediaTypes: ImagePicker.MediaTypeOptions.Images }
    const res = from === 'camera'
      ? await ImagePicker.launchCameraAsync(opts)
      : await ImagePicker.launchImageLibraryAsync(opts)
    if (res.canceled || !res.assets?.[0]?.base64) return
    const a = res.assets[0]
    const ext: 'jpg' | 'png' = (a.uri || '').toLowerCase().endsWith('.png') ? 'png' : 'jpg'
    const name = (a.fileName || a.uri || '').split('/').pop() || `label.${ext}`
    setPreview(`data:image/${ext === 'png' ? 'png' : 'jpeg'};base64,${a.base64}`)
    setPhotoName(name)
    setBusy('read')
    try {
      const r = await readLabel(a.base64!, ext)
      setReading(r.reading)
      setReference((r.reading?.reference || '').trim())
      setReason(reasonText(r.reading?.reason))
      setPhase('confirm')
    } catch (e) {
      Alert.alert('Could not read the photo', e instanceof Error ? e.message : 'Try another photo.')
      setPreview(null)
    } finally {
      setBusy(null)
    }
  }

  const confirmAndPrint = async () => {
    const ref = reference.trim()
    const refusal = printableRefusal(ref)
    if (refusal) { Alert.alert('Check the reference', refusal); return }
    setBusy('print')
    try {
      // The PERSON's reference, with the platform's reading riding along, so the audit row keeps both
      // and a package that goes back to the wrong vendor is traceable to the character that was
      // wrong and to whoever approved it.
      const r = await makeBarcode({ reference: ref, reading, photo_name: photoName })
      setMade(r)
      setPhase('printed')
    } catch (e) {
      Alert.alert('Could not make the barcode', e instanceof Error ? e.message : 'Try again.')
    } finally {
      setBusy(null)
    }
  }

  const print = async () => {
    if (!made) return
    try {
      // The SERVER's own SVG, printed as it came. Nothing here re-derives bar geometry, so a label
      // type declared as a QR needs no code on this screen (the promise `lib/export.tsx` makes on
      // the web, kept the same way).
      await Print.printAsync({ html: printHtml(made.reference, made.svg) })
    } catch (e) {
      Alert.alert('Could not open the printer', e instanceof Error ? e.message : 'Try again.')
    }
  }

  return (
    <Screen>
      <OfflineBanner />
      <ScrollView contentContainerStyle={styles.container}>
        <H1>Barcode rescue</H1>
        <Body dim>
          A drop-off label that will not scan: photograph it, check the reference against the label,
          and print a code that scans.
        </Body>

        {/* What this tenant has declared. Said plainly rather than hidden, because it changes what a
            photo read can do — and never blocks the two things that always work. */}
        {profiles.data && profiles.data.available !== false && (profiles.data.declared ?? 0) === 0 ? (
          <Card style={styles.notice}>
            <Text style={styles.noticeText}>
              No label types have been set up for your company yet, so printed text cannot be matched.
              Reading the barcode in the photo still works, and so does typing the reference in by
              hand. Setting them up is done on the web platform.
            </Text>
          </Card>
        ) : null}

        {phase === 'shoot' ? (
          <>
            <Card>
              <H2>1. Photograph the label</H2>
              <Body dim>With the package in your hand:</Body>
              <View style={{ gap: spacing.xs, marginTop: spacing.sm }}>
                {PHOTO_STEPS.slice(0, 4).map((step, n) => (
                  <View key={n} style={styles.step}>
                    <Text style={styles.stepNo}>{n + 1}</Text>
                    <Text style={styles.stepText}>{step}</Text>
                  </View>
                ))}
                <View style={styles.step}>
                  <Text style={styles.stepNo}>5</Text>
                  <Text style={styles.stepText}>
                    Then check the reference against the label before you print. A marked character is
                    one a camera often gets wrong.
                  </Text>
                </View>
              </View>
            </Card>
            <Button title="📷 Photograph the label" onPress={() => shoot('camera')} loading={busy === 'read'} />
            <Button title="Choose an existing photo" variant="secondary" onPress={() => shoot('library')} disabled={busy !== null} />
          </>
        ) : null}

        {phase === 'confirm' && reading ? (
          <>
            {preview ? <Image source={{ uri: preview }} style={styles.photo} contentFit="contain" /> : null}
            <Card>
              <H2>2. Check it against the label</H2>
              <Body dim>{provenanceLine(reading)}</Body>

              {/* The reference as the platform read it, character by character, with the ones a
                  camera confuses marked. Marked, NEVER substituted: choosing between 0 and O is
                  guessing at somebody's reference. */}
              {reading.reference ? (
                <View style={styles.charRow}>
                  {reading.reference.split('').map((c, n) => (
                    <Text key={n} style={[styles.char, marks.has(n) && styles.charMarked]}>{c}</Text>
                  ))}
                </View>
              ) : null}

              {reading.redrawn?.length ? (
                <Body dim>
                  {reading.redrawn.map((r) => `read ${r.printed} as ${r.read_as}`).join(', ')} — the
                  label’s typeface draws that character differently.
                </Body>
              ) : null}

              <Text style={styles.fieldLabel}>The reference that will be printed</Text>
              <Input
                value={reference}
                onChangeText={setReference}
                autoCapitalize="characters"
                autoCorrect={false}
                spellCheck={false}
                placeholder="Type it from the label"
              />
              {edited ? <Body dim>Edited — the record will keep both what was read and what you print.</Body> : null}
              {reason ? <Text style={styles.reason}>{reason}</Text> : null}

              {reading.other_codes?.length ? (
                <View style={{ marginTop: spacing.sm }}>
                  <Text style={styles.fieldLabel}>Other codes on this paper</Text>
                  {reading.other_codes.map((c) => <Text key={c} style={styles.otherCode}>{c}</Text>)}
                  <Body dim>
                    These scanned, but none of them matches a label type your company has declared, so
                    none is offered as this package’s reference.
                  </Body>
                </View>
              ) : null}
            </Card>
            <Button
              title={reference.trim() ? `Print a barcode for ${reference.trim()}` : 'Type the reference to carry on'}
              onPress={confirmAndPrint}
              disabled={!reference.trim()}
              loading={busy === 'print'}
            />
            <Button title="Take another photo" variant="secondary" onPress={reset} disabled={busy !== null} />
          </>
        ) : null}

        {phase === 'printed' && made ? (
          <>
            <Card>
              <H2>3. Print it and put it on the package</H2>
              <Text style={styles.printedRef}>{made.reference}</Text>
              {/* The server's SVG, shown as it came. */}
              <Image
                source={{ uri: `data:image/svg+xml;utf8,${encodeURIComponent(made.svg)}` }}
                style={styles.code}
                contentFit="contain"
              />
              {made.verified_symbology === false ? (
                <Body dim>
                  This code is drawn in a symbology the platform has not verified against a real
                  scanner for this label type. Scan it before the package leaves.
                </Body>
              ) : null}
              {made.note ? <Text style={styles.reason}>{made.note}</Text> : null}
            </Card>
            <Button title="🖨 Print" onPress={print} />
            <Button title="Rescue another package" variant="secondary" onPress={reset} />
          </>
        ) : null}
      </ScrollView>
    </Screen>
  )
}

const styles = StyleSheet.create({
  container: { padding: spacing.lg, gap: spacing.md, paddingBottom: spacing.xxl },
  notice: { borderColor: colors.primary },
  noticeText: { color: colors.text, fontSize: font.small, lineHeight: 20 },
  step: { flexDirection: 'row', gap: spacing.sm, alignItems: 'flex-start' },
  stepNo: {
    color: colors.primaryText, backgroundColor: colors.primary, fontSize: font.tiny, fontWeight: '800',
    width: 20, height: 20, borderRadius: 10, textAlign: 'center', lineHeight: 20, overflow: 'hidden',
  },
  stepText: { color: colors.text, fontSize: font.small, lineHeight: 20, flex: 1 },
  photo: { width: '100%', height: 180, borderRadius: radius.md, backgroundColor: colors.surfaceAlt },
  charRow: { flexDirection: 'row', flexWrap: 'wrap', marginVertical: spacing.sm },
  char: {
    color: colors.text, fontSize: font.h3, fontWeight: '700', fontFamily: 'monospace',
    paddingHorizontal: 3, paddingVertical: 2,
  },
  charMarked: {
    color: colors.primaryText, backgroundColor: colors.danger, borderRadius: 3,
  },
  fieldLabel: { color: colors.textDim, fontSize: font.small, marginTop: spacing.sm, marginBottom: spacing.xs },
  reason: { color: colors.text, fontSize: font.small, lineHeight: 20, marginTop: spacing.sm },
  otherCode: { color: colors.textDim, fontSize: font.small, fontFamily: 'monospace' },
  printedRef: { color: colors.text, fontSize: font.h2, fontWeight: '800', fontFamily: 'monospace' },
  code: { width: '100%', height: 120, marginTop: spacing.sm, backgroundColor: '#ffffff', borderRadius: radius.md },
})
