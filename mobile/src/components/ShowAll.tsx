import React from 'react'
import { Pressable, StyleSheet, Text } from 'react-native'

import { colors, font, radius, spacing } from '@/theme'

// THE CONTROL THAT OPENS A CUT LIST (owner report 2026-12-16; see src/lib/row-cap.ts for the rule).
//
// `label` is the sentence `moreLabel` produced, and a NULL label means there is nothing to open or
// close — the control draws nothing at all rather than a dead button, because a reader cannot tell a
// button that does nothing from one that is broken.
export function ShowAll({ label, onPress }: { label: string | null; onPress: () => void }) {
  if (!label) return null
  return (
    <Pressable onPress={onPress} style={styles.btn} hitSlop={6}
      accessibilityRole="button" accessibilityLabel={label}>
      <Text style={styles.text}>{label}</Text>
    </Pressable>
  )
}

const styles = StyleSheet.create({
  btn: {
    alignSelf: 'stretch', alignItems: 'center', paddingVertical: spacing.sm,
    borderRadius: radius.md, borderWidth: StyleSheet.hairlineWidth, borderColor: colors.border,
    backgroundColor: colors.surfaceAlt, marginTop: spacing.xs,
  },
  text: { color: colors.primary, fontSize: font.small, fontWeight: '800' },
})
