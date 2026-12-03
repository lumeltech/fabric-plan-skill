# Native chart typography completion

Arial on all authored text is part of this package's application-baseline profile,
not a Fabric requirement. With the profile, the builder authors it into the
definition, and `check-application-defaults` rejects non-Arial fonts, including
effective Matrix overrides and service-expanded `hiddenProperties_!!!_*` JSON.
Without it, the builder sets no font of its own: Planning grids and Page Navigators
state the product's default family, and other text inherits the product's font.

To normalize existing fonts in a candidate, run
`python scripts/plan.py construct-native arial-fonts --input fonts.request.json --out properties.json`
for each affected visual in a fresh export, with the request
`{"properties": <that visual's properties>}`. It covers the documented serialized style
boundaries (appearance, axes and secondary visual styles), existing font keys,
rich-text CSS and matrix font overrides without interpreting arbitrary strings.
Unknown formulas, field assignments and data remain unchanged, and embedded inputs
are never cloned. Publish the candidate with `api update`, then export again and
compare. Reading saved fonts back from a native expansion has no public route.
This checks saved definition styling, not UI rendering.

For an unrelated existing-report repair, retain intentional typography. Normalize
only for a build that carries the profile or an expressly requested font change.
