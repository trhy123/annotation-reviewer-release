# 10 Camera Motion Compensation Operations

[Back to the manual index](00_Annotation_Reviewer_User_Manual.md)

## 10.1 Purpose, coordinates and workflow

Camera registers the same static background locations across source pictures into a common reference space. It compensates translation, rotation, zoom and perspective changes of a plane. Scale then converts pixels to centimetres: Camera establishes correspondence, while Scale establishes physical size. See [Chapter 9](09_Scale_Operations.md). A stationary camera can leave Camera disabled. Strong parallax, moving backgrounds, different depths and rolling-shutter distortion may not share one valid planar transform.

Object boxes and original Anchor observations remain in their source-picture pixels. Display and mouse edits use the canvas mapping to read/write those source coordinates; screen pixels are not directly analysis coordinates. The reference frame defines the common space. It need not be the first picture, and its identity transform does not mean that the camera is stationary throughout the video.

Recommended workflow: verify video/annotation picture identity → choose a clear reference keyframe → place/track static Anchors → review the model and measurement region → inspect intermediate and boundary pictures → choose the display canvas → review Scale and Origin → save final results and reopen a copy. Review Scale and Camera independently.

## 10.2 Panel and manual keyframes

### 10.2.1 Controls

Open **Calibrate → Camera** on the command tab bar, next to Scale. Review Camera is at the right of the subtab label row. Names below are the English UI labels.

| Control | Actual purpose |
|---|---|
| Enable | Enable compensation; turning it off preserves Anchors and uses uncompensated source pictures, unlike Clear |
| Anchor | Tri-state marker visibility; does not add, remove or validate evidence |
| HUD / HUD scale | Camera information display; HUD scale adjusts motion-arrow length, not font size; HUD corresponds to Display → HUD → Camera |
| Set anchor | Select a named slot; blank deselects; remaining slots retain their names after another is deleted |
| Lock | Deselect and lock canvas Anchor editing; selecting a slot unlocks; not a permanent lock on all table/automatic operations |
| Add | Add the current keyframe, possibly initialized from interpolated positions that still require visual verification |
| Delete | Act on the selected observation, keyframe column, Anchor row or displacement |
| Clear | Clear the entire set of Camera motion evidence |
| Enabled slots | Enable the first 1–8 anchor slots; observations beyond this count remain stored and greyed out and can be re-enabled |
| Model | Auto or maximum permitted complexity; see 10.4 |
| Track | Track the currently selected individual background Anchor |
| Estimate | Prefill keyframes from adjacent-image displacement |
| Threshold | Displacement threshold in px for related motion indications, Estimate and redundant low-motion observation pruning; not Review Camera's click uncertainty |
| Review Camera | Measurement region, click uncertainty, ROI disagreement and reference keyframe; hover for current-frame diagnostics |

The header shows the actual state, configured model and geometry reference. For example, `Actual: Off · Configured: Perspective · Ref F1234 · 199 keys` indicates that compensation is disabled and the recorded keyframes are available. Enabled slots sets how many slots participate. Each keyframe header counts observations in those enabled slots. The table retains extra observations in grey so you can re-enable them later. Hover over the header to see the current frame and its observation count.

With Anchor checked, picture anchors and timeline `+` symbols appear on all pages. Partially checked (default) shows picture anchors on all pages and `+` only while **Calibrate** is active. Unchecked hides picture anchors and keeps `+` on **Calibrate**. This applies to both Scale and Camera. Picture anchors also require Enable.

### 10.2.2 Establish a reference keyframe

1. Enable Camera, initially leave Model on Auto, and choose slots for features that can be identified consistently. One point can support a translation assumption; it cannot verify the absence of rotation or zoom.
2. Seek to a clear picture showing the research region and fixed references. Select slot 1 in Set anchor and click a static feature, such as a corner or tick intersection. Drag the selected point or use arrow keys for adjustment. Avoid insects, reflections, shadows and moving objects.
3. Use slots 2, 3, etc. for distinct features distributed across the same research plane. Cover the target activity and ruler region where possible; a cluster in one corner provides weak evidence for distant areas.
4. Check the Geometry reference keyframe in the table and Review Camera. Adding an earlier observation leaves the selected common reference in place.
5. Add may initialize a keyframe from interpolation. Treat those positions as observations only after inspecting the actual picture. Repeatedly copying interpolated positions does not provide independent validation evidence.

### 10.2.3 Additional keys and connected Anchors

1. Seek to another picture and use each slot for the **same physical feature**. You may complete one slot across time or all visible slots at each keyframe.
2. Leave an occluded observation empty. Do not substitute a similar feature. New/replacement Anchors need overlapping observations with existing Anchors to connect to the same reference space. Separate groups with no overlap do not independently establish their relative position.
3. Sparse keys can work for smooth motion, but inspect intermediate pictures. Use denser genuine observations around rotation, zoom, shake and occlusion. An interpolated marker is not an independent observation at that frame.
4. Inspect the first and last pictures and each Anchor handover. Verify registration status and visible control points before measuring near these boundaries.

### 10.2.4 Table edits and deletion

Each column represents a keyframe labelled `Key n [frame] (observation count)`. Each Anchor has a position and a displacement from the preceding keyframe. Click a cell or header to seek and centre. Double-click a coordinate or displacement to enter integer pixel values `x, y`. Unedited observations, tracking results and internal matrices retain their precision. Double-click a column header to correct a frame number only when the observation belongs to the target frame.

The wheel scrolls horizontally; Alt＋wheel scrolls vertically. Columns share their width.

| Selection before Delete | Effect |
|---|---|
| Position cell | Clear that slot's observation at that frame |
| Entire column header | Delete the keyframe |
| Anchor position-row header | Delete the slot across keyframes |
| Displacement cells only | Set the selected displacement to zero, changing recorded positions rather than clearing observations |

Clear removes all motion evidence. Use History Undo/Redo and keep the original file. Lock primarily prevents accidental canvas edits; it does not prohibit all table, estimation or deletion actions.

## 10.3 Automatic support: Track and Estimate

### 10.3.1 Track one background feature

1. Enable Camera, open video, select an existing Anchor in a clear starting picture, and click Track. Tracking → Track Motion shows `Target: Anchor N`.
2. Select a background template as in [Chapter 8](08_Tracking_Instructions.md). Check template/search regions and Mark offset. Template centre and Anchor position may differ, but the final offset point must identify the same static feature.
3. Choose direction, search method and matching threshold; Run Auto. Matching uses original video, not already stabilized imagery treated as new raw evidence.
4. Pause on a mismatch, choose Correct, click the correct Anchor and Resume. Use Add Template or Alt＋Shift＋left-click to resample a template. Alt＋left-click during Camera tracking does not write object annotations and is not a replacement for Correct.
5. Finish commits this session as one Camera History edit; Cancel restores its starting state. Ctrl＋Z/Y and current/range deletion work within the session. Inspect this slot's keys and intermediate pictures, then repeat for other slots.

Camera Track creates no object Track ID and changes no other individual annotations. Class and Assist are not object-detection parameters here; Assist is disabled. Some slot-management actions are locked during the session to keep its target stable. Other slots and untouched pictures are preserved. Finish still requires Save to write the file.

### 10.3.2 Estimate whole-image translation

Estimate uses adjacent-image correlation to estimate translation and prefill keys according to Threshold. It is useful for stable texture and predominantly translational motion, but large foreground motion can bias it. Check static background features. Multiple generated slots are not independently tracked physical points and do not establish rotation, zoom or perspective.

Clicking the Threshold label can confirm pruning low-motion observations. Preserve motion boundaries, slot handovers and independent validation points. Judge compensation by static background alignment and correct target annotations; a straighter target trail alone is not evidence of correct registration.

## 10.4 Models, formulas and automatic review

### 10.4.1 What each mode represents

Let $q=(x,y)^T$ be common reference pixels and $p$ current source pixels. Forward Camera maps $p=T_f(q)$; analysis registration uses $q=T_f^{-1}(p)$. Counts below mean **different static Anchors connected to the common reference and observed at the same keyframe**, not the number of configured slots or historical points.

| Choice | Formula and degrees of freedom | Theoretical minimum | Scope and limits |
|---|---|---|---|
| Off (Enable unchecked) | $p=q$; no fitting | None | Stationary camera or an explicit choice of source coordinates; preserves Anchors and does not claim motion has been removed |
| Translation | $p=q+t$; 2 | 1 | Whole-image translation; one point cannot check rotation or zoom |
| Similarity | $p=sR(\theta)q+t$; 4 | 2 separated points | Translation, rotation and uniform scale; preserves shape/angles, excludes shear |
| Affine | $p=Aq+t$; 6 | 3 noncollinear points | Also unequal axial scale and shear; preserves parallelism; suitable for approximately affine view changes |
| Perspective | $p=\pi(H[x,y,1]^T)$; 8 | 4 nondegenerate points, avoiding any three collinear | Perspective mapping of one plane; cannot remove depth-dependent parallax |
| Auto | Compare the four motion families and choose a simpler supported model per keyframe | Depends on candidate | Changing motion complexity; does not always select maximum freedom |

$R(\theta)$ is a rotation, $A$ an invertible $2\times2$ matrix, $H$ an invertible $3\times3$ matrix defined up to overall scale, and $\pi([u,v,w]^T)=(u/w,v/w)$. Camera Perspective and Scale Homography share a mathematical family, but Camera connects image pixels while Scale establishes physical plane coordinates. Their parameters are not interchangeable.

**Model is a complexity cap.** Selecting Perspective may still resolve to Translation. A high-order label does not force unsupported pictures into that model; check the resolved status. In the new reviewed path, non-Translation models also require independent redundant Anchors: normally at least 3 for Similarity, 4 for Affine and 5 for Perspective, plus the checks below. The theoretical minimum only makes a solution possible.

When the actual model is below the manually selected cap, the selector adds a detail such as `Affine (Actual: Similarity)`. The saved choice remains Affine; displaying the actual model does not rewrite it. Reference frame, Unresolved and Off are also distinct states, rather than all being labelled as no camera motion.

### 10.4.2 Click error and fitting

Camera allows small discrepancies within the declared click uncertainty. Candidate comparison favours more consistent observations, then a lower RMS residual at equal support. The final fit uses the complete consistent set. Robust fitting can flag outliers while retaining the original observations.

For a candidate $T$, the diagnostic residual is $e_i=\|T(q_i)-p_i\|_2$ in source pixels. Translation, Similarity and Affine refit by their corresponding least-squares solutions; Perspective solves its homography with the complete consistent set. Exclusion or a large residual is a reason to inspect an Anchor, not proof that it was clicked incorrectly. Reference-point error, extrapolation and real parallax can also contribute.

### 10.4.3 Camera review settings and limits

Click Review Camera to open Camera review settings.

| Setting or check | Current meaning |
|---|---|
| Measurement rectangle | Required reliable research region, left/top/right/bottom in reference pixels; include analysed targets and relevant rulers |
| Click uncertainty | Localization error scale $\sigma$, default 1 px; training and leave-one-out residual limits are $3\sigma$, default 3 px |
| ROI disagreement | Allowed differences between eligible candidates and leave-one-out predictions at ROI probes, default 2 px |
| Geometry reference keyframe | Common reference with reliable saved Anchors; changes require review of dependent Scale, Origin and Marker evidence |
| Spatial support | Similarity needs one sufficiently spread direction, Affine/Perspective two; relevant singular values must be at least $4\sigma$, with estimated ROI extrapolation noise no greater than the disagreement limit |
| Leave-one-out validation | With redundant evidence, remove each consistent Anchor, refit, predict that point and compare ROI mapping; small training residual does not ensure this passes |
| Projection domain | Transform and inverse must remain usable over the relevant ROI without crossing a projective horizon; singular matrices are invalid |

The ROI noise estimate uses centred Anchor singular values and ROI distances as an extrapolation-sensitivity proxy. It is not full covariance propagation. Despite the symbol $\sigma$, Click uncertainty is currently a declared engineering error scale, not a statistically calibrated uncertainty for every click. Default $3\sigma$ must not be presented as a strict probabilistic confidence bound. Reference-point, current-point and newly connected Anchor errors are not all independently modelled.

A picture can be fittable yet lack independent validation. The ambiguity check compares candidates that meet spatial support and validation requirements. Diagnostics include differences between all fittable models to show sensitivity to model choice.

Change uncertainty/ROI only when evidence justifies it. Restricting the research ROI to the vicinity of Anchors can pass checks but does not establish equal reliability for distant analysed targets.

### 10.4.4 Resolved status and troubleshooting

| Status | Interpretation |
|---|---|
| Reference frame | Identity at the defined reference; does not mean the whole video has no camera motion |
| No motion | Valid identity at a non-reference picture |
| Translation / Similarity / Affine / Perspective | Model actually used for the current picture |
| Mixed | Interpolation between support keys using different models |
| Unresolved (red) | Current transform cannot be established reliably; not “no motion” |
| Off | Camera disabled |

Hover Review Camera for the current frame, actual Anchor names, individual residuals, leave-one-out errors, ROI changes and specific rejection reasons. Verify feature identity and frame number, then spatial coverage and occlusion handovers. Add genuine observations when needed. Residual ranking does not automatically move/delete Anchors. After correction inspect neighbouring keys and research locations far from the Anchor cluster as well as the original problem picture.

After editing Anchors, models or parameters, inspect the resolved model and grid. Allow the calculation to finish after dragging or typing. Direct edits enter History. Use Finish or Cancel to resolve tracking. Save uses the complete solution matching the current observations.

## 10.5 Canvas display, Grid and Scale binding

In Display → View Geometry choose one:

- **Fixed video** keeps the original video fixed in the viewer; Axis, Grid and references follow the background. Useful for inspecting original imagery.
- **Fixed canvas** uses a common expanded canvas to stabilize the background while video moves. Useful for arena-relative motion.

Choose **Fixed canvas** in Display → View Geometry. **Rotate** uses clockwise positive angles. Place +X or +Y in Markers to enable **Align to Origin**. This levels the positive X tangent at the origin. Under perspective an arrow placed away from the origin may still appear tilted. Video, grid and overlays move together and picking maps back to source pixels. Both `cpu_frames` and `mpv_gl` support Fixed canvas, rotation, alignment and plane rectification. **Rotate** and **Align to Origin** can switch directly to each other. Both may also be off.

**Rectify plane** displays the applied 2D calibration with the same pixels per centimetre in both directions. A measured square on the calibrated plane appears square. Local field uses the invertible part of the saved domain. Unsupported pixels stay black. A 1D ruler cannot define the transverse scale, so this control is disabled. Rectification applies to the displayed and exported view. Source annotations, physical coordinates and registration stay unchanged. Zoom and pan affect viewing only.

Grid requires a valid Scale and a valid mapping from the current picture to its defining plane. Merely changing a Camera model label should not erase a completed physical mapping defined wholly in one source picture: that pixel-to-cm mapping still belongs to the same immutable picture; Camera changes how to reach it. Rulers assembled from several source pictures, or with uncertain binding, must be re-registered from originals.

A ruler defined entirely in one verified source picture can retain its mapping when the Camera fingerprint changes. Keeping the Scale does not validate every Camera choice. If current/reference registration actually fails, keep source imagery and diagnosis, not a fabricated identity or centimetre grid. Grid coverage, measurement region, clipping and HUD sampling remain Scale settings; see Chapter 9.

## 10.6 Time, registration failure and recovery

Placement frame records the edit; Observation frame records a point's source picture; Camera keyframe records background Anchors; Geometry reference frame defines common space; PTS is source presentation time. For a ruler placed in picture 500 and reference 100, preserve picture-500 source pixels/time and calculate their mapping. Do not treat already registered points as fresh source observations.

Reviewed interpolation prefers source PTS, using a reliable FPS only when PTS is missing and recording the time source. Camera frame numbers identify decoded pictures, not fields of interlaced video. Export speed does not change source observation identities. See [Chapter 1 video export](01_Basic_Operations.md#16-exporting-annotated-video) for 50i, VFR, Speed, Video timing and sound.

Ordinary interpolation between valid support keys differs from recovering rejected-key gaps. New recovery limits are **at most two missing pictures and at most 150 ms between supports**. Endpoint holding permits at most one picture and 150 ms, with adjacent support-pose change over the ROI no greater than the click-error scale. Thus a first observed Anchor at picture 11 does not establish registration for pictures 1–10.

Remaining failures mark only affected pictures `source_fallback` or `unregistered`, preserving source pixels; later valid pictures may continue. Keep `observed`, `reestimated`, `interpolated`, `interpolated_short_gap` and `bounded_hold` provenance in final results. Continuous cm metrics must not bridge invalid gaps. Local field cannot repair failed Camera registration.

Expanded-canvas budget or display-boundary failure differs from an invalid individual Camera matrix. Safe cropping or source-picture fallback can retain viewability with explicit status. Physical overlays that cannot be mapped reliably must not imply valid measurement. Inspect evidence and model explanations before loosening limits over a long failed interval.

## 10.7 Saving and verifying results

### 10.7.1 Fit while editing; read results during analysis

Direct Anchor/table/settings edits enter working data and History; Track requires Finish. Save/Save as writes final per-picture Camera matrices, resolved models and quality states to SQLite Camera metadata, together with original Anchors, reference, registration policy and observations. Invalid pictures remain explicitly invalid; an identity matrix must not be manufactured to complete saving.

The final solution records source-picture domain, its provenance, input fingerprint, matrix checksum and a complete-result checksum covering models/quality too. Verified decoded-picture count or a complete PTS domain takes precedence; otherwise declared-count provenance is recorded. An out-of-range Anchor must not enlarge the actual video domain into an apparently valid count.

Analysis only validates and applies stored matrices. It does not refit Anchors or reselect models. Missing, changed-input and corrupt results report `missing_saved_camera_solution`, `stale_saved_camera_solution` and `invalid_saved_camera_solution` respectively; none silently triggers fitting. Camera disabled is an explicit legal identity. An unfinished editor project with Camera enabled but no Anchor can retain its unfinished state, but cannot masquerade as completed physical registration.

### 10.7.2 Check registration support

If per-picture Camera transforms are missing, check the reference picture, Anchors and model in Reviewer and save a separate copy. Analysis reads the stored solution.

Before and after a Camera change, inspect boundary frames, Anchor handovers and the measurement area. Compare the mapped Scale, Origin and fixed markers and check whether invalid frames affect the analysis window.

For example, a project can have its first Camera Anchor at picture 11 while Scale is defined in picture 1. A Scale-only update should first retain the saved Camera. Changing the registration policy may leave pictures 1–10 without registration support. Inspect the source video and add genuine boundary observations, or explicitly mark those pictures unusable; do not copy picture-11 coordinates as picture-1 clicks. This registration issue does not prove that the Homography length/angle constraints cannot fit.

### 10.7.3 Before saving and exporting

1. Check beginning, middle, end, occlusion and rapid changes; verify actual feature identity and intermediate pictures.
2. Inspect resolved model, invalid pictures and reference; review Scale/Origin/Marker binding to the proper source plane.
3. Check boxes, trails, Axis, Grid, HUD and mouse selection in both canvas modes. Save and reopen a copy; verify final matrices and quality states are unchanged.
4. Export a short clip to verify video, annotation and sound timing before full export. See Chapter 1 for output timing and [Chapter 16](16_Output_Data_Analysis_Guide.md) for validity and final-result contracts in analysis.
