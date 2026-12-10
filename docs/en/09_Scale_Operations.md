# 9 Scale Calibration and Grid Operations

[Back to the manual index](00_Annotation_Reviewer_User_Manual.md)

## 9.1 Before calibration: choose the coordinates you need

Scale converts pixels to centimetres and defines spatially varying scale. Camera registers frames into a common stationary reference space; Origin defines the single global zero. These functions are distinct. For a stationary camera, Scale can be set without Camera. For a moving camera, establish reliable background registration first ([Chapter 10](10_Camera_Operations.md)); a Scale bound to an explicit source-image plane keeps its metric parameters when Camera changes. Recompose frame registration; review further when the binding is unknown, reference planes are mixed or observations are repositioned. Set Origin and other fixed references using [Markers, Chapter 11](11_Markers_and_Events_Operations.md).

Confirm the video/annotation pairing, visible tick centres, known physical lengths or angles, and the measurement plane. A planar calibration does not establish real three-dimensional distances for points at different depths.

| Task | Recommended route | Result |
|---|---|---|
| Known global px/cm | Enter a number | Uniform 2-D cm |
| One known interval | Two-point ruler, Auto | Default Uniform 2-D cm |
| Multi-tick ruler with changing along-ruler scale | Enter every adjacent length, Auto | Ruler-based 2D with a first-tick cross-axis assumption |
| Parallel rulers | Auto, reference ruler plus checks | Uniform or Ruler-based 2D |
| Independent lengths and physical angles | Review, Auto | Compare Uniform, Affine and Homography |
| Only along-ruler measurements | Explicit Ruler 1D | One-dimensional cm |
| Explicitly desired local scale field | Local field | Exploratory 2-D cm within its valid domain |

Distinguish evidence editing, candidate preview and committed active geometry. **Apply selection accepts the fitted solution in working data; Save or Save as writes its final numerical parameters, observations and diagnostics. Analysis evaluates the saved parameters without fitting again or selecting another model.**

## 9.2 Scale panel and a new calibration

### 9.2.1 Controls

Open **Edit → Scale** on the command tab bar.

| Control | Purpose |
|---|---|
| px/cm | Global ratio or local scale range; a displayed range cannot be directly edited as one number |
| Edit / Apply | Start the transaction; numeric scales can be applied directly; ruler evidence normally opens review |
| Add bar | Create a ruler with no default physical length |
| Pin bar | In Fixed canvas, rebind an eligible single ruler to the Camera reference frame; does not supply length |
| Exclude/restore | Toggle selected rulers in the fit; preserve observations and omit affected angle constraints |
| Model list | Auto or a specific model; selection is not commitment |
| Review | One nonmodal review for all seven choices; no separate Ruler, 2D fit or Local field button |
| Delete bar | Remove selected whole bars and their dependent angles from the draft; undo by cancelling the draft or undoing the committed change |
| Update (Geometry revision) | Review historical geometry and revisions, not ordinary ruler editing |
| Scale metric / Condition / Next / Details | Current model, conditioning, evidence suggestions and diagnostics; optional evidence for a more complex model does not mean the current model is invalid |

### 9.2.2 Known numeric scale

1. Click Edit and enter a positive px/cm value, e.g. `20`.
2. Click Apply. If bars and angle constraints already exist, confirm only if you intend to replace them with the numeric ratio.
3. Check physical grid spacing, set Origin, and save. The global numeric ratio declares equal scale on both axes; no ruler line is needed.

### 9.2.3 Two-point ruler with one known length

1. Seek to a clear frame with a fixed reference. Choose Edit → Scale → Edit, then Add bar.
2. Drag both endpoints to the physical ticks. Clicking a point selects it; clicking another position can move the selected point. Click the selected point again to deselect it.
3. Left-click the segment to open its floating editor. Enter its actual length in cm, e.g. 10; press Enter or the confirm button.
4. For a new calibration select Auto, then click Review or Apply to open review. A valid candidate appears on the main canvas.
5. Keep the default isotropic assumption, inspect the preview, click Apply selection, and Save/Save as.

To remove a whole bar, select it with Ctrl+click (or Locate ruler/point in Review) and click Delete bar. Delete removes a selected point, or the selected whole bar(s) when only bars are selected. Removing a bar also removes its angle constraints; remaining IDs are not renumbered. Delete is different from Exclude/restore and from clearing a length. If the last measured bar is removed, explicitly provide a new metric model or confirm removal of Scale; the old metric scale must not silently return.

A complete two-point ruler with one length is not a three-point ruler with missing evidence. Do not add unnecessary ticks just to obtain a more complex model. New intervals start blank; values inferred from an existing grid are not independent measurements. Confirming a blank removes that interval constraint; supply it again or explicitly mark the entire bar Direction only.

Rulers are straight lines, not curved outlines. They can be observed on different frames but must be registered into the same Scale plane. Reference frame, placement frame and per-point source observations are distinct and need not be frame 1.

### 9.2.4 Three or more ticks and a gradient ruler

1. Create the endpoints as above. Right-click the segment at each real intermediate tick to insert a point.
2. Deselect the point and left-click each interval. For adjacent lengths 15 cm and 5 cm, enter `15` and `5` separately, not the total 20 twice.
3. Zoom in and check the physical tick centres and lengths. At least three ticks and two complete intervals are needed to establish a gradient; a gradient is not implied merely by the point count.
4. Inserting a tick in an already measured segment requires both new interval lengths. To delete a point, right-click to select it and right-click again; Delete also removes a selected point; deleting a middle tick combines lengths only when both were known. Recheck adjacent lengths and angle constraints after removal.
5. Auto fits the longitudinal data. A constant scale within observation uncertainty selects Uniform; a supported gradient selects Ruler-based 2D. Review as in §9.5.

**Missing ticks or actual interval lengths must be supplied.** The transverse assumption cannot invent longitudinal lengths; a historical total alone does not identify all intervals.

## 9.3 Multiple rulers and direction/angle evidence

### 9.3.1 Parallel rulers

Repeat Add bar, placement and length entry. Auto chooses the ruler with the most ticks (then the longest span) as the reference and validates other parallel rulers. It can complete missing transverse evidence by the default assumption. Correct conflicting lengths or placements instead of arbitrarily ignoring a ruler.

### 9.3.2 Direction-only bars

A direction bar legitimately has no length. It supplies direction or an explicit physical-angle relation, not an absolute scale.

1. Add bar, place the endpoints, and open the segment editor.
2. Check Direction only and confirm. This applies to the entire bar, not to a missing interval of a metric ruler. To return to a metric ruler, uncheck it and supply all lengths.
3. Ctrl-click the two relevant lines. Enter their known physical angle in the floating editor. Use the ray-direction button (↔) if necessary to distinguish the angle from its supplement. Image angles are not necessarily physical angles.
4. Review and apply. At least one independent valid length or declared global scale is needed for cm coordinates. With only direction bars, retain pixels and direction evidence.

Enter physical angles strictly between 0 and 180 degrees; confirming a blank removes that constraint. A known rectangular board supports 90 degrees. Arbitrary wall marks with unknown geometry do not. The displayed image angle helps locate the rays; it is not automatically a physical measurement.

### 9.3.3 Independent plane constraints

Distribute differently oriented measured rulers across the research area and add known angles. Do not cluster evidence in one corner or assume an image right angle is a physical right angle. Choose Auto in the model list and click Review. The application compares identifiable models. If the experiment calls for Homography, select it explicitly and jointly fit all valid evidence in that mode. Small observation differences are allowed within a justified noise budget. Weak leave-one-ruler predictions require review; missing inputs, degeneracy or a substantial inconsistency still need correction.

## 9.4 All seven choices: scope, evidence and equations

The list contains **Auto, Uniform, Ruler 1D, Ruler-based 2D, Affine, Homography and Local field**. Auto is a selection policy. The other six are user-facing model choices; an internal `homography` payload is further distinguished by its version and assumptions, including the restricted ruler-based construction.

| Choice | Required evidence or assumption | Appropriate use | Main limitation |
|---|---|---|---|
| Auto | Complete intervals; physical angles where available; default first-tick cross-axis completion | Routine model review | May require a manual choice when predictions disagree or independent validation is weak |
| Uniform | Positive px/cm, or one length with accepted isotropy | Approximately constant scale across the research plane | No anisotropy or spatial perspective correction |
| Ruler 1D | Complete measured ruler and declared positive direction | Longitudinal positions and displacements only | One-dimensional cm inside the measured interval/click band; no plane grid or area |
| Ruler-based 2D | Complete single/parallel rulers plus default or measured transverse direction, local ratio and reference | Longitudinal gradient with no independent transverse evidence | A complete conditional plane; not independently measured arbitrary perspective |
| Affine | Independent lengths/angles; metric rank 3/3 | Direction-dependent scale and shear | Parallel lines stay parallel; no position-dependent perspective scale |
| Homography | Independent, well-distributed planar constraints; metric rank 5/5 | Perspective on a common plane | Must check domain, conditioning and validation; five drawn lines need not provide rank five |
| Local field | Complete local lengths and explicit field/domain selection | Exploratory coordinates when that model is intended | Its chart and domain must be retained; not proof of a globally measured Euclidean metric |

Let $p=(x,y)^T$ be pixels in the **fixed Scale definition plane**, $F$ the metric map and $o$ the mapped Origin. Two-dimensional coordinates are $P=F(p)-F(o)$; distances are $\|F(p_2)-F(p_1)\|$. Camera registration precedes this step. Display axis conventions do not change physical distances.

### 9.4.1 Auto is a selection policy

Auto has no separate coordinate equation. It validates points and complete intervals without inventing lengths.

- For complete single/parallel rulers, fit the longitudinal relation first. Constant scale selects Uniform; a supported gradient selects Ruler-based 2D. Other parallel rulers must be compatible.
- With independent planar evidence, compare Uniform, Affine and Homography using residuals, rank, domain and validation. Prefer a simpler acceptable model when ROI distance/local-scale predictions agree. Material disagreement is model ambiguity, not something a grid can resolve by itself.
- Complex models without independent validation require review. An explicitly requested Homography stays Homography; the application must not silently substitute Affine or Local field.

### 9.4.2 Confirming first-tick equal cross scale

**Equal cross scale at first tick** means that local perpendicular px/cm at the first tick equals the local longitudinal px/cm there. It preserves the longitudinal gradient; it does not make scale uniform everywhere.

Keep the default checkbox in Ruler/Auto review. The direction, local ratio and reference location are filled automatically. **The checkbox is pending; Apply selection confirms the assumption and Save persists the resulting parameters.** Independent transverse measurements can replace it with a direction, ratio, reference and evidence description. An intentional reversed longitudinal direction is preserved. Choose Ruler 1D explicitly for longitudinal-only analysis.

Missing transverse evidence can be completed by this declared assumption. Missing longitudinal ticks or actual interval lengths cannot. Direction-only bars legitimately have no length.

### 9.4.3 Uniform

For $s>0$ pixels per centimetre,

$$
F(p)=\frac{p}{s},\qquad d=\frac{\|p_2-p_1\|}{s}.
$$

One known interval gives $s=\text{pixels}/\text{centimetres}$. For example, 150 pixels over 5 cm means 30 px/cm, and 60 pixels means 2 cm. Several directions can verify isotropy. One measured segment plus an accepted isotropy assumption is also a complete 2-D model, although both directions have not been independently measured.

### 9.4.4 Ruler 1D

Project onto the ruler axis to obtain pixel coordinate $q$, and fit it against cumulative measured length $r$:

$$
q(r)=\frac{ar+b}{cr+1},\qquad r(q)=\frac{q-b}{a-cq}.
$$

$c=0$ is uniform; $c\ne0$ expresses a longitudinal gradient. The selected axis direction fixes the sign. Three ticks with two complete intervals are the minimum gradient evidence; extra independent ticks provide validation. The fit must be monotonic over its observed interval, preserve strictly increasing raw tick order and satisfy along/off-line click residual checks. For four or more ticks, new fits use the linear solution as an initializer and minimize geometric pixel residuals $\sum_i[q_i-q(r_i)]^2$. Clicks and real interval lengths are retained unchanged. This does not refit coefficients already saved in historical files. Output is one-dimensional cm referenced to the first tick, not a two-dimensional point anywhere in the plane. New fits use the observed endpoint-to-endpoint pixel interval as their support. With noise, an accepted clicked endpoint may map slightly below zero or above the stated total length; it remains valid without clipping its fitted value. Historical saved models retain their earlier evaluation semantics.

### 9.4.5 Ruler-based 2D

Resolve pixels into $(q,v)$ along the ruler and an independent transverse direction. With the same $a,b,c$ and longitudinal sign $\varepsilon$, the implementation constructs

$$
X=\frac{k v}{a-cq},\qquad Y=\frac{\varepsilon(q-b)}{a-cq},\qquad
k=\frac{a-cq_{\rm ref}}{s_\perp}.
$$

$s_\perp$ is local transverse px/cm at the stated reference. At the same point the along-ruler px/cm is $(a-cq)^2/(a-bc)$; the default clicked first point has $q=0$ and therefore uses $a^2/(a-bc)$. A nonzero $b$ from a multi-tick least-squares fit must not substitute the derivative $a-bc$ evaluated at a different point, $q=b$. The default reference is the first tick, with a perpendicular direction and equal local longitudinal/transverse scale. This creates complete conditional coordinates for distances and areas. Internally $c=0$ is a restricted affine map and $c\ne0$ a restricted homography. The gradient survives; it is not replaced by a mean px/cm. The domain must stay on a valid branch of $a-cq\ne0$.

### 9.4.6 Affine

$$
F(p)=Ap+t,\qquad d^2=\Delta p^T(A^TA)\Delta p.
$$

$A$ is an invertible $2\times2$ matrix. Lengths and angles alone do not identify global translation and rotation. The symmetric metric $G=A^TA$ has three independent components, hence **Affine r/3**. This differs from six parameters in a general affine transformation including translation. Three nearly parallel rulers need not supply rank three.

### 9.4.7 Homography

$$
F(x,y)=\left(
\frac{h_{11}x+h_{12}y+h_{13}}{h_{31}x+h_{32}y+h_{33}},
\frac{h_{21}x+h_{22}y+h_{23}}{h_{31}x+h_{32}y+h_{33}}
\right).
$$

A general $3\times3$ homography has eight degrees of freedom after removing common scale. This length/angle calibration does not identify global translation and rotation (three freedoms), leaving five metric parameters: **Homography r/5**. It does not use the usual four known image/world point pairs, so that point-count rule is not the relevant test here.

Multiple rulers are fitted jointly by weighted nonlinear least squares. Residuals need not vanish; acceptance also depends on click uncertainty, distribution, domain and independent validation. Fitted predictions never replace the original measured lengths or angles. A planar map cannot remove parallax from out-of-plane motion.

### 9.4.8 Local field

Each ruler supplies a local ratio $s_i(p)$. With distance $d_i(p)$ to the ruler run and positive softening distance $\ell$, the field is

$$
s(p)=\frac{\sum_i w_i(p)s_i(p)}{\sum_i w_i(p)},\qquad
w_i(p)=\frac{1}{\ell^2+d_i(p)^2}.
$$

The current fixed chart uses a saved integration reference $a=(a_x,a_y)$:

$$
F_a(x,y)=\left(\int_{a_x}^{x}\frac{du}{s(u,y)},\quad
                  \int_{a_y}^{y}\frac{dv}{s(x,v)}\right),\qquad
P=F_a(p)-F_a(o).
$$

Changing Origin subtracts a constant and does not move the integration reference. This construction generally does not satisfy $J_F=s^{-1}I$ everywhere: one local px/cm cannot replace the full map for arbitrary distances, angles and areas. Area uses the chart Jacobian/projected FOV. Save the anchor, softening, fitted component coefficients and reviewed domain with the final model. See §9.6 for operations.

## 9.5 Review, preview, diagnose and commit

1. Click Review (or Apply when changed evidence needs review) to open nonmodal review. It shows the active and previewed models. Choose Auto or a specific candidate.
2. Valid candidates preview on the **main canvas**, not inside the review window. Inspect Grid, Axis and ruler; seek, zoom and pan freely.
3. Ordinary use needs only the model and transverse assumption. Expand Show advanced settings and diagnostics for the measurement region, direction, click uncertainty, relative length error, angle error, ROI disagreement and fit diagnostics. General plane and directional review expose different relevant tolerances.
4. If no candidate is available, the active model remains visible and Apply selection is disabled. Read the ruler/interval/point ID, along/off-line residual, the applicable click-error limit, length/angle residuals, rank and validation. Locate ruler/point seeks to the observation and selects the relevant evidence. Use Edit rulers to modify it.
5. Supply a missing real interval, correct an off-line tick, or verify conflicting lengths/angles against the experiment. Exclude/restore permits excluding a demonstrably unreliable selected ruler without deleting it. Set click uncertainty to reflect actual placement precision. The fit can accommodate small measurement differences; substantial conflicts still need investigation rather than a larger uncertainty chosen merely to pass.
6. Keep this window open while editing. Model selection, length/angle edits, point moves, exclusions and settings automatically refresh the preview after a short debounce; Recalculate is optional. During a pending calculation the active geometry is shown, and Apply selection is disabled. The main model list and review list share the selected draft model while editing. A saved model is preselected on entering Edit; Auto is a deliberate choice, not a reset on reopening the window. Revert preview restores the active display. Apply selection commits as one History operation. Cancel/Keep original retains the active model and discards the candidate.
7. Save writes the current file; for substantial geometry changes use Save as to keep the previous file. Undo/Redo applies to committed changes and is not a substitute for preserving historical files.

### 9.5.1 Residuals, colours and validation

| Diagnostic | Interpretation and next action |
|---|---|
| Red error | Missing/degenerate evidence or a residual above its review limit; locate the observation and check it |
| Yellow warning | A small difference explained by click noise, or a weak independent prediction; review a conditional model, without declaring one ruler wrong |
| Insufficient rank | The parameters are not identified; add independent directions/locations |
| Large Condition | Small input changes can greatly affect predictions; inspect distribution and ROI |
| Weak/unavailable leave-one-ruler prediction | The remaining controls do not predict the removed ruler reliably; that ruler may be essential rather than wrong |
| Auto ambiguity | Several models fit but disagree across the ROI; choose from experimental knowledge or add independent evidence |

In the Scale overlay, each visible ruler always has its ID. Normal measured bars use stable identity hues; direction-only bars use violet; yellow means review and red means conflict or missing declared evidence. Excluded bars are grey and marked ×. A global model warning does not accuse any particular bar of an incorrect measurement.

Read the selected model's diagnostics first. An angle belongs to a pair of bars: highlight both, with text explaining that a residual cannot identify a unique culprit. Colour is accompanied by a severity label.

A Homography may have rank 5/5 but only five scalar constraints (e.g. two lengths and three angles). It can then fit these constraints almost exactly, yet extrapolate poorly between and beyond them. Do not clear an otherwise valid length to force zero residual. Keep independent measured lengths distributed over depth. Compare accepted candidate predictions in the ROI, including for an explicitly chosen Homography; a large discrepancy is model sensitivity, not a measured accuracy error. A weak or minimally constrained model may still be previewed and explicitly accepted, but should not be automatically treated as independently verified.

General plane and directional-ruler length/angle review default to a 1% length tolerance floor, 0.5-degree angle floor and 1-pixel click standard deviation. The pixel unit is a **pixel in the Scale reference-image coordinate system**, not an enlarged on-screen pixel; preview zoom does not change this unit. For each observation, use the larger of its stated tolerance floor and three propagated click standard deviations through the fitted map. A short direction bar legitimately has a larger angular noise budget than a long one; this is not a blanket increase in angle tolerance. Leave-one review separates observation noise from training-parameter sensitivity. Broad prediction uncertainty is not automatic validation or a calibrated global confidence interval.

**Review click error over a whole multi-tick ruler.** A separate fixed 3-pixel rejection at every tick causes false rejection to rise with the number of observations. For $n$ ticks the default whole-ruler budget uses $\alpha=0.01$. For a tick at fractional position $t$ between the endpoints, the first-order endpoint-defined-line uncertainty bound is

$$
\sigma_{\rm eff}(t)=\sigma_{\rm click}\sqrt{1+(1-t)^2+t^2},\qquad
L(t)=\sigma_{\rm eff}(t)\sqrt{2\ln(n/\alpha)}.
$$

A combined along/off-line residual below its applicable $L(t)$ can produce a candidate; a residual exceeding the old three-click-sigma level remains a yellow warning. This 99% family-wise engineering budget assumes independent isotropic Gaussian click errors and local propagation. **It is not a 99% accuracy guarantee for centimetre coordinates.** The software does not infer a larger click sigma from the same residuals to make a fit pass. Declare 2 px or 4 px only when justified by real image/mark localisation uncertainty; that value is retained.

An interval residual on the fitted primary ruler is the difference of two reviewed tick residuals, not independent evidence against those same ticks. If its ordinary length limit is exceeded but the two propagated tick budgets still explain it, the candidate retains **conditional review** with the ordinary limit, applicable shared budget and actual difference. Conflicting independent rulers still require correction. Missing ticks/interval lengths, reversed tick order, gross outliers and invalid projection domains cannot be repaired or approved by increasing this budget.

For example, lengths of 50/45/35 cm can fit as 49.979/44.989/35.023 cm while a pair of roughly 200-pixel direction bars has a 0.85-degree angular residual. Investigate that pair's noise and independent validation instead of describing all rulers as impossible to fit. Software-drawn intermediate ticks are not independent observations.

### 9.5.2 Keyboard and cancellation layers

Enter/the confirmation button commits a floating length/angle entry; confirming blank removes its constraint. Delete removes a selected tick. Esc first closes floating editors, then deselects the point/lines, and finally cancels the uncommitted Scale transaction. The first Esc does not necessarily roll back everything. Cancel a bad preview or use History Undo after commitment, while retaining historical file backups.

## 9.6 Local field: explicit choice and valid domain

1. Enter complete evidence and select Local field. Expand advanced settings and choose the measurement rectangle; its minimum x/y corner defines the fixed integration reference.
2. Recalculate, check domain diagnostics and preview. A folded or invalid derivative domain cannot be applied as valid; correct evidence or choose a reliable domain.
3. Valid Local field results can support 2-D analyses under the chart definition. Keep `exploratory_local_field` or the historical quality label. Check the projected FOV for area metrics. This is not proof of a globally measured Euclidean plane.
4. Apply selection and save. Do not use Local field to conceal a failed plane fit.

## 9.7 Measurement area and Grid coverage

- **Measurement rectangle** declares the research area and affects valid/extrapolated status.
- **Observation area** describes coverage of the ruler observations.
- **Grid coverage** controls drawing only and does not change the coordinate contract.

Expand advanced settings; bounds are `left, top, right, bottom` in Scale reference pixels. Set measurement area offers Current view, Video coverage (bounding rectangle of registered video coverage), Expanded canvas or Draw area. These are shortcuts to declare a rectangle, not proofs of measurement accuracy. For historical data without an ROI, compatibility defaults to the reference image rectangle. Camera motion may reveal areas outside it; review the experimental region rather than silently enlarging it. Calculable values outside the region are extrapolated.

In Display → Metric grid enable Grid; set Grid coverage to Entire canvas, Measurement area or Observation area. Set Size (cm), e.g. 5; Width, e.g. 1.5; Opacity (%), e.g. 80; Style, Color and Outline as needed. Zero is fully transparent, 100 fully opaque. The old shipped alpha=120 default migrates to 80%; other custom values are converted proportionally, while old line width/style remain. Thin dotted lines can look faint at low opacity.

Entire canvas extends along the valid projection branch, including black margins. Equal physical spacing can have varying pixel spacing. Invalid branches or folds must interrupt the grid; Local field is limited by its valid domain and Ruler 1D supplies no 2-D grid. The scale HUD responds to visible content, zoom and crop; see [Chapter 14](14_Settings_and_Performance.md).

## 9.8 Historical projects, saved solutions and batch upgrades

### 9.8.1 What stays, and what changes

Preserve the original SQLite, pixel clicks, physical lengths, per-point frame/PTS, model and historical analysis. Complete valid Uniform/Affine/Homography and explicitly defined 2-D Local field models are not replaced just because they are old. Complete directional/parallel evidence can receive the default first-tick cross-axis assumption **in Reviewer or the dedicated upgrade tool**. Missing longitudinal evidence must be completed; direction-only bars remain legitimate. Explicit `1d_only` intent is preserved.

1. Open the old SQLite; pending review may appear, or reopen it with Update.
2. Review Scale and Camera candidates independently. Selecting a Scale Homography does not activate a different Camera version. Camera candidate failures such as unregistered frames are not length conflicts; Active geometry restores the saved state.
3. Preview the same model's residuals, domain and coordinates. To replace a complete old Local field with Homography, select Homography explicitly.
4. Apply selection and Save as a new revision, preserving the original file.

### 9.8.2 SQLite stores the solution; analysis only evaluates it

A committed Scale saves its final matrix or ruler/field coefficients, domain, assumptions, fitting version, diagnostics and original observations. `fit_result_version=scale-fit-result-v1` identifies the parameter snapshot. Analysis evaluates that stored map and its domain: no least-squares solve, repeated ruler fit or model selection is performed on load.

Historical files with complete matrices, scalar ratios or stored line-fit coefficients can be decoded directly. Files that need fitting to obtain a complete solution report `needs_scale_upgrade` in default analysis, retain source pixels and require a prior upgrade. `scale_mode='saved'` replays stored numerical parameters and also does not estimate missing ones. Only Reviewer/dedicated upgrade code explicitly uses `upgrade_candidate` to create a new solution; review and persist it before analysis.

`scale_px_per_cm` is a convenient summary, while `scale_calibration` contains the complete model. A mean ratio cannot reproduce a variable calibration. Boutlist can map the full JSON and numeric summary independently; simple numeric summaries must not overwrite a complete model. Coordinate contracts, time and extrapolation policy are covered in [Chapter 16](16_Output_Data_Analysis_Guide.md).

### 9.8.3 Batch classification

Run a read-only inventory/plan first, then create new revision copies only for eligible automatic upgrades. Do not overwrite originals.

- **Automatic:** complete evidence, known coordinate binding, equivalent migration or a defined default transverse assumption, reliable final parameters and no outstanding manual-review reason.
- **Manual review:** model ambiguity, noise-tolerated disagreement needing confirmation, weak validation, uncertain Camera binding or changed ROI. Identify relevant rulers/angles and their residuals.
- **Blocked:** missing ticks/intervals, no absolute scale, unidentifiable parameters or an invalid projection domain preventing a usable candidate.
- **Keep saved model:** a complete 2-D model already meets the requirements and no mode change was requested.

Automatic coverage is not evidence of quality. Every new SQLite must contain the final numerical solution; analysis does not finish the fit on its behalf.

A conditional candidate does not invalidate the historical model. Locate the orange ticks or intervals, then approve that specific candidate in the batch plan. Approval is bound to its fingerprint; changing observations or click sigma requires a new plan. Automatic and explicitly approved conditional cases remain separate in the report. Missing evidence or the absence of a valid solution cannot be bypassed by approval.

## 9.9 Final checks and troubleshooting

| Symptom | Action |
|---|---|
| Apply selection disabled; no new preview | Select a candidate; read diagnostics; correct missing ticks/intervals via Edit rulers and recalculate |
| Gradient grid still shows old segmented lines | Check active/preview labels; resolve the failed candidate before changing coverage |
| Grid only occupies part of the canvas | Check coverage, valid branch and model type; do not enlarge the scientific domain just to draw more lines |
| Scale stale/grid missing after Camera edit | Check the fixed source-plane binding, current Camera quality and grid coverage; a fingerprint change alone does not invalidate a known fixed plane |
| Analysis reports needs_scale_upgrade | Generate and save a final solution in Reviewer/the upgrade tool; analysis does not refit |
| Poor conditioning | Inspect evidence distribution, residuals and validation; do not claim unrestricted extrapolation |
| Hive seems to move the origin | Verify Origin and Hive references; Hive is not a second coordinate system |

Check stationary references at the beginning, middle and end, physical lengths, model assumptions, measurement ROI and active model. Save and reopen a sample; for research, verify the coordinate contract, time basis, model source, status and unit. A visually pleasing grid alone is not an accuracy test.
