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
| Independent lengths and physical angles | Auto; Review Scale when needed | Compare Uniform, Affine and Homography |
| Only along-ruler measurements | Explicit Ruler 1D | One-dimensional cm |
| Explicitly desired local scale field | Local field | Exploratory 2-D cm within its valid domain |

Distinguish evidence editing, candidate preview and committed active geometry. **Apply selection accepts the fitted solution in working data; Save or Save as writes its final numerical parameters, observations and diagnostics. Analysis evaluates the saved parameters without fitting again or selecting another model.**

## 9.2 Scale panel and calibration workflow

### 9.2.1 Controls

Open **Calibrate → Scale** and choose Edit. The panel shows the model, measurement area, bars, ticks and constraints. Check the grid on the canvas and the status below the controls as you edit.

| Row | Controls | Purpose |
|---|---|---|
| 1 Scale/model | px/cm, Model, Edit/Apply, Cancel | Numeric ratio, Auto or explicit model, commit/cancel the draft |
| 2 Bars | Bar, Add bar, Metric, Direction, Enable, Disable, Delete | Select, create, set role, enable/disable or remove bars |
| 3 Points | Point, X, Y, Frame, Locate, Add point | Select L/P identity, edit integer pixel observations, locate the source picture or insert a point |
| 4 Constraints | Constraint, value, unit, Set intervals, Add angle, Clear | Edit lengths and real angles, enter genuinely equal intervals together, add/clear constraints |
| 5 Area/assumption | Area, Draw, Cross, Click σ (px), settings | Measurement extent, cross-axis assumption, click uncertainty and advanced settings |
| Summary | Completeness, model, counts, primary issue | See pending/accepted/conditional/conflict/incomplete status; the second compact line gives absolute-scale and affine/homography rank progress; Review Scale gives the full report |

Select a bar, tick or constraint on the canvas or in the panel. X and Y are integer source-image pixels. Frame identifies a decoded picture. With a tick selected it refers to that observation. Select whole bars to inspect their frames, or clear the selection to inspect all bars. A shared frame number enables Locate. Different frames display Multiple. Ref indicates that only reference coordinates are known. A question mark indicates an unknown frame. Inspection preserves subpixel precision.

Place ticks on one clear picture where possible. If the camera moves, place L1 when the upper ruler is visible and L2 when the lower ruler becomes visible. Camera registers observations into a shared Scale reference plane. This requires connected static background references and stationary rulers on the same measurement plane.

In Edit, enter a target Frame and press Enter to reproject a selected point, selected bars or all bars when nothing is selected. The source record is retained. The entire change is cancelled if any point is unregistered or outside the target image. Use Locate to verify the projected positions. They provide no independent measurement evidence. Placement frames belong to individual ticks. For a numeric scale without bars, enter a Frame and press Enter to record the picture used for the ratio. The ratio and Camera reference frame stay unchanged.

Use **Rebind to Camera reference** in the settings menu to change an eligible reference binding. Ordinary multi-frame calibration uses Camera registration directly.

### 9.2.2 Known numeric scale

1. Click Edit, enter a positive px/cm value, e.g. `20`, and choose Auto or Uniform.
2. Inspect the live 2-D Grid. A valid numeric ratio supplies absolute scale even with zero bars. Confirm replacement of existing ruler evidence only when intended.
3. Apply, set Origin and save. Cancel restores the previous complete calibration.

If 5 cm spans 150 px, enter `30` px/cm; 60 px then equals 2 cm. A variable range `[min,max]` is a summary, not a new constant calibration.

### 9.2.3 Two-point ruler with one known length

1. Seek a clear frame with a fixed reference. Open Calibrate → Scale, click Edit and Add bar, and keep Metric selected.
2. Place the two endpoints on the actual tick centres. Alternatively choose Bar=L1 and Point=P1/P2 and edit X/Y or nudge with the arrow keys. Locate seeks the original observation.
3. Click the body of a bar to select or deselect it. Double-click an interval and enter its length, e.g. 10 cm. You can also select `L1:P1–P2` in Constraint. Confirm the entry to update the candidate, Grid, model and diagnostics.
   Double-click a **point** on a measured bar to enter the readings for the entire bar on the image. Entering `0, 30, 45` for P1, P2 and P3 sets intervals of 30 and 15 cm. Give one reading per point, strictly increasing or decreasing. The ticks retain the starting value and direction. For example, `5, 25` labels the bar from 5 up to 25 with the same 20 cm intervals. Double-click a **segment** to change only that length.
4. A complete two-point ruler in Auto normally yields 2-D Uniform with equal-axis scale. Inspect the preview and Apply an accepted candidate directly; conditional candidates require reviewing their specific reason.
   Choose long references with clear endpoints in one plane. For 2D measurements, cover both directions and the edges of the measurement area. Avoid concentrating every bar at a single point. For observations on different frames, verify Camera registration before comparing the grid with independent landmarks.
5. Save or Save as writes the final parameters. Moving evidence or viewing a candidate alone does not modify the committed model.

A two-point ruler needs one real length. Do not fill measured lengths from the displayed grid or an older fit. Clearing a length removes a constraint; it does not delete the bar or automatically make it direction-only.

### 9.2.4 Three or more ticks and a gradient ruler

1. Set the endpoints, then use Add point or the canvas insertion shortcut for genuine intermediate ticks.
2. Enter each actual adjacent length, e.g. 15 cm and 5 cm, rather than entering their sum twice. Set intervals can enter equal physical spacings together, only if known to be equal.
3. Inserting a tick into a measured interval requires both new true lengths. The old total alone does not determine the split. Check tick order, locations and source frames.
4. Auto fits the longitudinal relation. Compatible constant ratios yield Auto (Uniform); a supported gradient yields Auto (Ruler-based 2D), retaining the gradient and completing the transverse scale at the first tick by default. Both provide 2-D centimetres; Ruler 1D requires explicit choice.
5. Inspect the full study region, Apply to confirm the model and assumptions, then save to SQLite.

**Missing ticks or true longitudinal intervals require evidence.** The transverse assumption cannot fill those omissions. A ruler represents a physical straight line, not a curved contour. Multi-frame observations must be registered into a common Scale plane while retaining their original frames and evidence.

### 9.2.5 Deletion, enable/disable and undo

The Delete button and keyboard Delete invoke the same selection command. With a selected tick on a bar of three or more points, remove that point. On a two-point bar, removing either point removes the whole bar. With only bar selection, remove selected bars, including multiple bars. Point selection takes priority; no selection disables the action. In text editors Delete remains native text deletion and never deletes a track.

Deleting a middle tick merges its adjacent lengths only when both are known; otherwise the merged interval remains unknown. Removing an endpoint removes its adjacent interval. Removing a bar removes its dependent angles and exclusion state; surviving L identifiers are not renumbered, and removed IDs are not reused within the draft. P labels follow the current tick order; all selections and diagnostics update together. Recheck endpoint-dependent angle directions. Clear removes only the selected length or angle constraint.

Disable retains evidence and its grey L label without fitting it; Enable restores it. Both accept multiselection and panel-only operation. All edits update the candidate automatically. Draft Undo/Redo and Cancel protect uncommitted changes; History Undo handles committed changes. Removing the last effective scale requires explicit removal or replacement, never silent resurrection.

## 9.3 Multiple rulers and direction/angle evidence

### 9.3.1 Parallel rulers

Repeat Add bar, placement and true interval entry. For parallel measured rulers, Auto chooses the most observed reference ruler (then the larger span on a tie) and checks other rulers for compatibility. The transverse assumption can complete missing cross-axis scale. Do not discard reliable independent lengths just to eliminate residuals. Disable suspect evidence reversibly and retain its reason.

### 9.3.2 Direction-only bars

Direction bars legitimately lack length: they provide angular rather than absolute-scale evidence.

1. Add a bar and place its points. Select the bar and use the role dropdown to choose **Metric** or **Direction**. Direction bars supply angle constraints. Check all interval lengths when switching back to Metric.

   Dashed angle suggestions and hollow ticks remain visible when available. Select an affected bar to isolate its suggested direction. Interval guides appear on pointer movement and fade after about 0.65 seconds. Select a bar or tick in Edit to keep its guide visible. Interior ticks stay on the endpoint line. For three or more off-line observations, the guide minimizes perpendicular distances. When a tick is selected, the other points define the line. Use **Align selected tick** or **Align entire bar** in Settings.

   Uniform uses the same pixels per centimetre everywhere and in every direction. An interval warning can show suggested ticks beside the bar. Angle warnings apply to both metric and direction bars. Each guide holds the other bar fixed, rotates the current ray about its starting point in the measurement plane, then projects it back. These are alternative adjustments. The constraint alone cannot identify the misplaced bar. A two-point direction bar alone has no target angle. A better fit does not establish that the intervals or lengths are correct, and these guides leave the observations unchanged.

2. Click bars in turn, Ctrl-click them or check them in Select bars. Exactly two selected bars open the angle editor. Selecting a third retains all three. Deselect down to two to edit the angle again. You can also choose a pair with Add angle. Reverse a ray (↔) to distinguish an angle from its supplement.

3. Enter a physical angle strictly between 0° and 180°, e.g. 90° for genuinely perpendicular edges. The image angle is not a measurement of the real angle. Clear removes the angle constraint.
4. An independent real length or valid numeric scale is required for centimetres. Direction-only evidence without an absolute scale remains an incomplete/pixel model, not a missing-length metric ruler.

### 9.3.3 Independent plane constraints

Distribute measured rulers, direction bars and independent physical angles across the study region. Auto compares compatible models live. Explicitly select Affine or Homography when the experimental design justifies it. A manual choice is retained; reasonable noise is jointly fitted. Diagnose conditional candidates, conflicts, missing rank and invalid domains as described in §9.5.

Independent validation omits one bar and its constraints at a time, then uses the remaining measurements to predict that bar. A full-rank fit that passes all other checks can be applied directly when omission leaves too few constraints. See **Review Scale → Advanced** for details. If predictions are possible but unstable, compare the measurements, point positions and predictions.

## 9.4 All seven choices: scope, evidence and equations

Choose **Auto** to let the available measurements determine the model. To specify a model, select **Uniform, Ruler 1D, Ruler-based 2D, Affine, Homography or Local field**. Ruler-based 2D constrains a planar transform using the ruler direction and the transverse scale.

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
- When Auto requests a model choice, use the recorded plane and measured lengths to decide. An explicit Homography selection keeps that model.

### 9.4.2 Confirming first-tick equal cross scale

One ruler directly measures its longitudinal distances. With the default **Equal P1**, the perpendicular local px/cm equals the along-ruler local px/cm at the first tick. The model preserves changes in scale along the ruler. Apply or Apply selection confirms this draft assumption and the numerical model. For measured transverse evidence choose Measured and specify the direction angle, local px/cm, reference point and evidence in advanced settings. Explicitly reversed along-axis direction is retained. Ruler 1D is only for along-ruler measurement.

Missing transverse evidence can be completed by a declared assumption; missing longitudinal ticks or actual interval lengths cannot. Direction-only bars do not require lengths.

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

$c=0$ is uniform; $c\ne0$ expresses a longitudinal gradient. The selected axis direction fixes the sign. Three ticks with two complete intervals are the minimum gradient evidence; extra independent ticks provide validation. The fit must be monotonic over its observed interval, preserve strictly increasing raw tick order and satisfy along/off-line click residual checks. For four or more ticks, fits use the linear solution as an initializer and minimize geometric pixel residuals $\sum_i[q_i-q(r_i)]^2$. Clicks and real interval lengths are retained unchanged. Output is one-dimensional cm referenced to the first tick, not a two-dimensional point anywhere in the plane. Fits use the observed endpoint-to-endpoint pixel interval as their support. With noise, an accepted clicked endpoint may map slightly below zero or above the stated total length; it remains valid without clipping its fitted value.

### 9.4.5 Ruler-based 2D

Resolve pixels into $(q,v)$ along the ruler and an independent transverse direction. With the same $a,b,c$ and longitudinal sign $\varepsilon$, the implementation constructs

$$
X=\frac{k v}{a-cq},\qquad Y=\frac{\varepsilon(q-b)}{a-cq},\qquad
k=\frac{a-cq_{\rm ref}}{s_\perp}.
$$

$s_\perp$ is local transverse px/cm at the stated reference. At the same point the along-ruler px/cm is $(a-cq)^2/(a-bc)$; the default clicked first point has $q=0$ and therefore uses $a^2/(a-bc)$. A nonzero $b$ from a multi-tick least-squares fit must not substitute the derivative $a-bc$ evaluated at a different point, $q=b$. The default reference is the first tick, with a perpendicular direction and equal local longitudinal/transverse scale. This creates complete conditional coordinates for distances and areas. Internally $c=0$ is a restricted affine map and $c\ne0$ a restricted homography. The gradient survives; it is not replaced by a mean px/cm. The domain must stay on a valid branch of $a-cq\ne0$.

**Output axes.** Ruler-based 2D calibrations use Reference image +X by default. The fitted plane is rotated so that the rightward image tangent at the saved reference location points along positive output X. The default reference is the centre of the Scale reference image. If image dimensions are unavailable, use that frame's pixel (0, 0). Both locations require a valid projection branch. Changing zoom or the measurement area leaves the reference fixed. Rebinding to a different Camera reference frame maps the saved point and tangent into that frame. Origin defines the zero point.

Rotation preserves handedness, distances, speed magnitude and area. X/Y, bearings and signed components depend on the chosen axes. Select **Review Scale → Advanced → Output axes** to choose Reference image +X or Along bar. Confirm changes before applying them and use Save as to preserve both definitions. A perspective grid follows the projection away from the reference location. Ruler 1D uses its along-bar direction.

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

The fixed chart uses a saved integration reference $a=(a_x,a_y)$:

$$
F_a(x,y)=\left(\int_{a_x}^{x}\frac{du}{s(u,y)},\quad
                  \int_{a_y}^{y}\frac{dv}{s(x,v)}\right),\qquad
P=F_a(p)-F_a(o).
$$

Changing Origin subtracts a constant and does not move the integration reference. This construction generally does not satisfy $J_F=s^{-1}I$ everywhere: one local px/cm cannot replace the full map for arbitrary distances, angles and areas. Area uses the chart Jacobian/projected FOV. Save the anchor, softening, fitted component coefficients and reviewed domain with the final model. See §9.6 for operations.

## 9.5 Review, preview, diagnose and commit

Placing or dragging points, confirming lengths/angles, changing the model, enabling/disabling bars, editing uncertainty or choosing the area updates the draft automatically, even with Review Scale closed. While dragging, draw observations immediately and refresh Grid at a bounded rate; a pause or release triggers complete fitting, Auto comparison and independent validation. Incomplete text is not a new observation; submit only validated field values to the solver.

The panel and **Review Scale** share a draft. Auto shows the resolved model in parentheses, or indicates a pending calculation or model choice. Expand **Advanced** to inspect fit settings, residuals, holdout validation and model differences within the measurement area.

| Status | Meaning | Action |
|---|---|---|
| Accepted (green) | The selected model meets the calibration requirements | Apply directly |
| Accepted (light blue) | Full rank with insufficient evidence for an independent check only | Apply directly. See Advanced for details |
| Conditional (yellow) | A usable mapping with a specific discrepancy or unstable independent predictions | Inspect the highlighted measurements and conditions before confirming |
| Conflict | Substantially incompatible declared evidence | Locate and verify observations, uncertainty and reference binding; ordinary acceptance cannot bypass it |
| Incomplete / Invalid | Missing required evidence, rank deficiency, degeneracy or invalid projection/domain | Supply evidence or correct the choice/domain; no complete-model commitment |

Updating indicates a pending fit. The picture, grid and scale readout follow the same draft across tabs. When measurements conflict, a drawable trial mapping remains visible for comparison with physical marks. If no mapping can be drawn, the canvas shows pixels and available observations. Previewing does not change saved annotations. Only a fit that passes the checks can be applied. Grid style and opacity follow Display settings.

Outside editing, Review Scale initially displays the saved active model without refitting. When Auto finds multiple compatible models with material prediction differences, it requests an explicit choice and recommends compatible models with independent validation and simpler structure first; this is not an automatic commitment.

Select an underlined interval such as **L2:P2–P3** in the Scale status or under **Next step** in Review Scale to locate the measurement and open the length editor. An angle opens the angle editor. A point selects its tick. When endpoints overlap, select the bar first to give its points priority. Revert preview shows the applied calibration. Closing the window restores the draft preview.

**Using Guide to decide what to do**

Use **Guide** next to Review Scale for the complete list of measurements and proposed locations. Review Scale shows the current model and the next action separately. **Advanced** shows the residuals, validation results and a table whose rows locate the measurements. If a proposed Camera cannot map a frame to the reference frame, inspect nearby anchors in Camera. You can keep the current Camera while checking Scale.

- **Missing length.** Select the interval and enter the measured length. Use a direction bar for angle evidence alone. Affine requires rank 3 and Homography rank 5. Repeating evidence at the same position and orientation may leave the rank unchanged.
- **Interval or angle outside tolerance.** The menu identifies the constraint and shows the input, fitted or independently predicted value and available tolerance. Select the entry to locate it. Check source ticks, coplanarity, placement frames and camera compensation. Where the constraints determine a correction, dashed guides indicate proposed ticks or angle directions. A length alone cannot identify which endpoint to move. Never substitute predictions for measurements.
- **Unstable independent prediction.** After omitting a bar, small errors in the remaining points can shift its predicted measurements substantially. Check measured values and positions before adding known lengths at other locations or angles.
- **Additional bars.** When additional evidence is needed and a location can be suggested, a green dashed line indicates where to look for a known length. Guide prioritizes directions absent from the measured bars, then positions away from parallel bars. With two diagonals and a central vertical bar, look for a known width and a vertical length away from the center. Click the line to create a draft bar, drag the line to move it or drag an endpoint to aim it. Align the endpoints with real marks on the same plane and enter the measured length. Click elsewhere to dismiss. A suggestion has no effect on the fit.

Apply or Apply selection commits the same current solution to History. Save/Save as persists it to SQLite. Prefer a new file for significant revisions; Undo/Redo does not replace file backups.

### 9.5.1 Residuals, colours and validation

| Diagnostic | Interpretation and next action |
|---|---|
| Red error | Missing/degenerate evidence or a residual above its review limit; locate the observation and check it |
| Yellow warning | A small difference explained by click noise, or a weak independent prediction; review a conditional model, without declaring one ruler wrong |
| Insufficient rank | The parameters are not identified; add independent directions/locations |
| Large Condition | Small input changes can greatly affect predictions; inspect distribution and ROI |
| Weak/unavailable leave-one-ruler prediction | The remaining controls do not predict the removed ruler reliably; that ruler may be essential rather than wrong |
| Auto ambiguity | Several models fit but disagree across the ROI; choose from experimental knowledge or add independent evidence |

In the Scale overlay, each visible ruler always has its L identifier. Show L1:P1, L1:P2, etc. for selected, edited or diagnosed bars; generated centimetre tick marks are not observations. Dense labels can be reduced while selected/problem points remain locatable. Diagnostic rows identify `L1:P2`, `L1:P2–P3` or `L3 ∠ L5` and show input, prediction, residual, applicable limit and unit. Normal measured bars use stable identity hues; direction-only bars use violet; yellow means review and red means conflict or missing declared evidence. Excluded bars are grey and marked ×. A global model warning does not accuse any particular bar of an incorrect measurement.

Read the selected model's diagnostics first. An angle belongs to a pair of bars: highlight both, with text explaining that a residual cannot identify a unique culprit. Colour is accompanied by a severity label.

Two nonparallel three-point rulers give four lengths. With one known angle, a nondegenerate layout can reach Homography rank 5/5. Exactly five independent constraints can determine the model even though a near-zero residual cannot verify accuracy farther away. When an independent check is the only missing evidence, the status is light blue. No extra bar or adjustment of aligned ticks is required.

General plane and directional-ruler review retain the 1% length and 0.5-degree angle tolerance floors. Interactive Scale fits start with an adjustable 4-pixel click uncertainty; preserve any previously declared budget. The pixel unit is a **pixel in the Scale reference-image coordinate system**, not an enlarged on-screen pixel; preview zoom does not change this unit. For each observation, use the larger of its stated tolerance floor and three propagated click standard deviations through the fitted map. A short direction bar legitimately has a larger angular noise budget than a long one; this is not a blanket increase in angle tolerance. Leave-one review separates observation noise from training-parameter sensitivity. Broad prediction uncertainty is not automatic validation or a calibrated global confidence interval.

Click σ defaults to 4 px in Scale reference pixels. The read-only panel shows the recorded value or leaves the field blank when none was recorded.

For example, a 10 cm interval predicted as 10.13 cm may exceed the 1% tolerance floor yet remain inside a propagated limit of 0.77 cm. Weak held-out predictions and a 3% ROI discrepancy between compatible models describe model validation/sensitivity, not a mistaken bar. Keep valid evidence, compare the models and explicitly accept a conditional solution when justified. Holdout uncertainty alone does not colour the removed bar yellow.

Useful starting presets are fine 0.5–1 px, normal 2–4 px, rough 8–16 px or custom. This is an engineering localisation-uncertainty scale, not stroke width or a maximum displacement. Thick/blurred marks may warrant a larger value based on the repeatability of the actual centre estimate; zoom does not alter source-pixel uncertainty. Physical length/angle uncertainty is distinct from clicking error. Propagate source observation uncertainty into the Scale reference space when using Camera, and inspect prediction quality across the study ROI. A larger budget can reconcile observations without establishing parameter identifiability or physical accuracy. Do not automatically increase it until a fit passes; verify the default using independent known-truth perturbations and retain the distinction between conditional acceptance and substantial conflict.

**Review click error over a whole multi-tick ruler.** A separate fixed 3-pixel rejection at every tick causes false rejection to rise with the number of observations. For $n$ ticks the default whole-ruler budget uses $\alpha=0.01$. For a tick at fractional position $t$ between the endpoints, the first-order endpoint-defined-line uncertainty bound is

$$
\sigma_{\rm eff}(t)=\sigma_{\rm click}\sqrt{1+(1-t)^2+t^2},\qquad
L(t)=\sigma_{\rm eff}(t)\sqrt{2\ln(n/\alpha)}.
$$

A combined along/off-line residual below its applicable $L(t)$ can produce a candidate; a residual exceeding three times the click standard deviation remains a yellow warning. This 99% family-wise engineering budget assumes independent isotropic Gaussian click errors and local propagation. **It is not a 99% accuracy guarantee for centimetre coordinates.** The software does not infer a larger click sigma from the same residuals to make a fit pass. Declare a budget justified by actual image/mark localisation uncertainty; retain it with the fit.

An interval residual on the fitted primary ruler is the difference of two reviewed tick residuals, not independent evidence against those same ticks. If its ordinary length limit is exceeded but the two propagated tick budgets still explain it, the candidate retains **conditional review** with the ordinary limit, applicable shared budget and actual difference. Conflicting independent rulers still require correction. Missing ticks/interval lengths, reversed tick order, gross outliers and invalid projection domains cannot be repaired or approved by increasing this budget.

For example, lengths of 50/45/35 cm can fit as 49.979/44.989/35.023 cm while a pair of roughly 200-pixel direction bars has a 0.85-degree angular residual. Investigate that pair's noise and independent validation instead of describing all rulers as impossible to fit. Software-drawn intermediate ticks are not independent observations.

### 9.5.2 Keyboard and cancellation layers

Enter/the confirmation button commits a floating length/angle entry; confirming blank clears that constraint. Delete follows §9.2.5. Esc first cancels area drawing or a floating editor, then selection, then the entire draft. Native text editing takes priority. Narrow panels offer a horizontal scrollbar. Arrow keys nudge an explicitly selected point only with no text-editor focus. Draft Undo/Redo must not modify object tracks or another page's history.

## 9.6 Local field: explicit choice and valid domain

1. Enter complete evidence and select Local field. Expand advanced settings and choose the measurement rectangle; its minimum x/y corner defines the fixed integration reference.
2. Inspect the automatically recalculated domain diagnostics and preview. A folded or invalid derivative domain cannot be applied as valid; correct evidence or choose a reliable domain.
3. Valid Local field results can support 2-D analyses under the chart definition. Keep `exploratory_local_field`. Check the projected FOV for area metrics. This is not proof of a globally measured Euclidean plane.
4. Apply selection and save. Do not use Local field to conceal a failed plane fit.

## 9.7 Measurement area and Grid coverage

- **Measurement rectangle** declares the research area and affects valid/extrapolated status.
- **Observation area** describes coverage of the ruler observations.
- **Grid coverage** controls drawing only and does not change the coordinate contract.

Area defaults to **Expanded canvas**. With Camera enabled, the canvas encloses the registered corners of valid pictures and the reference picture. Its edges are rounded outwards with 4 px of drawing space on each side. This padding may be blank and supplies no measurement evidence.

Expanded canvas starts with this rectangle. The program registers box centres, Origin and other coordinate and direction markers in the Scale reference plane and extends the bounds to cover them. The fitted parameters stay fixed. Perspective projections must remain on the same valid branch. A Local field must pass a fold check over the enlarged area. Extending the bounds adds no independent measurements.

**Video coverage** bounds the valid picture corners in the Scale reference plane without padding. Rotation or perspective can also change the bounds. With Camera off, both choices start from the source picture. **Current view** captures the visible region at selection time and stays fixed during zoom. Draw a rectangle or enter bounds for **Custom area**. Reopening a project retains the saved measurement domain.

Advanced bounds are `left, top, right, bottom` in Scale reference pixels. Manual editing selects Custom area. The selected strategy remains visible. Apply keeps the rectangle and its policy. Choose Custom area for fixed bounds. Calculable values outside it are extrapolated.

In Display → Metric grid enable Grid; set Grid coverage to Entire canvas, Measurement area or Observation area. Set Size (cm), e.g. 5; Width, e.g. 1.5; Opacity (%), e.g. 80; Style, Color and Outline as needed. Zero is fully transparent, 100 fully opaque. Thin dotted lines can look faint at low opacity.

Entire canvas extends along the valid projection branch, including black margins. Equal physical spacing can have varying pixel spacing. Invalid branches or folds must interrupt the grid; Local field is limited by its valid domain and Ruler 1D draws guides perpendicular to the measured segment at the Grid spacing. A vertical ruler gives horizontal lines. Transverse distance remains uncalibrated. The scale HUD responds to visible content, zoom and crop; see [Chapter 14](14_Settings_and_Performance.md).

## 9.8 Review, saving and batch checks

### 9.8.1 Review the calibration

Opening a project loads saved results and converts equivalent parameter representations automatically. **Review Scale** opens when a transverse assumption, Local field anchor or missing measurement area needs confirmation. Check the model, lengths, angles, reference picture and domain against the footage. Use Edit bars to correct observations. Choose **Apply selection** to accept the candidate or Cancel to dismiss the preview. Review Camera support and Scale constraints separately.

### 9.8.2 Save and read results

Use Save as to store the reviewed calibration in a separate SQLite file. Retain the source and its analysis results. The saved record includes final matrices or coefficients, the domain, assumptions, diagnostics and frame-linked observations. Reopen the copy to check its model and grid. Analysis evaluates the saved parameters.

### 9.8.3 Batch checks

Run a read-only preflight. Check model choice, independent validation, domain, Camera support and timing separately. Supply missing ticks and interval lengths. Resolve model disagreement and shared uncertainty budgets using experimental evidence. Produce separate copies for inputs that pass the checks. Chapter 16 gives the commands and verification procedure.

## 9.9 Final checks and troubleshooting

| Symptom | Action |
|---|---|
| Apply selection disabled | Wait for the fit or use the diagnostics to locate and correct the observations. A conflict grid is for inspection only |
| Grid unchanged after moving a tick | Check for Updating, Incomplete or Conflict, then verify the ticks, actual lengths and Grid coverage |
| Grid only occupies part of the canvas | Check coverage, valid branch and model type; do not enlarge the scientific domain just to draw more lines |
| Scale stale/grid missing after Camera edit | Check the fixed source-plane binding, current Camera quality and grid coverage; a fingerprint change alone does not invalidate a known fixed plane |
| Scale is unavailable for analysis | Verify lengths, reference frames and the measurement area in Reviewer. Apply and save the calibration. |
| Poor conditioning | Inspect evidence distribution, residuals and validation; do not claim unrestricted extrapolation |
| A single ruler has a yellow exclamation mark | Check the point or interval, residual and limit on the panel. Use Review Scale to locate the observation. An off-line tick or interval residual above the basic tolerance can trigger a warning on one ruler. |

Check stationary references at the beginning, middle and end, physical lengths, model assumptions, measurement ROI and active model. Save and reopen a sample; for research, verify the coordinate contract, time basis, model source, status and unit. A visually pleasing grid alone is not an accuracy test.
