# Annotation Reviewer 0.78 | Licensing and third-party notices

## Scope

The original Annotation Reviewer source, including the GUI, inference worker,
geometry backend, build scripts and example code, is licensed under the GNU
Affero General Public License, version 3 only (SPDX: AGPL-3.0-only). See LICENSE.
This includes the project's Python modules distributed in the
ar-analysis-geometry 2.0.0+g9dfdc9057660 wheel. The software comes without
warranty to the extent permitted by law.

The original manuals, README text and other original written documentation
are licensed under Creative Commons Attribution 4.0 International
(SPDX: CC-BY-4.0). See LICENSES/CC-BY-4.0.txt. Credit the Annotation Reviewer
contributors, retain existing author credits, link to the source and the
licence, and indicate changes. These are separate grants for code and
documentation. Neither grant changes the rights in external media, research
data, model files, third-party components or marks.

Source revision: trhy123/annotation-reviewer 9dfdc905766018b970742bf3188bb71af99e7413.
Release: https://github.com/trhy123/annotation-reviewer-release/releases/tag/0.78
Documentation licence: https://creativecommons.org/licenses/by/4.0/

## Desktop components

This source distribution does not contain the desktop executables, model
weights or external runtime binaries. Those components retain their own
terms. The following notes identify the main dependencies and are not a
complete inventory of every binary on every platform.

* PySide6 and Shiboken6 provide the Qt interface. Qt terms vary by module.
  The open-source Qt Virtual Keyboard module included in the Windows CUDA
  bundle is GPLv3. Many other Qt modules offer LGPLv3. Preserve the actual
  module notices and the user's ability to replace LGPL libraries.
  https://doc.qt.io/qt-6/licensing.html
  https://doc.qt.io/qt-6/qtvirtualkeyboard-index.html
* The separate InferenceWorker uses Ultralytics YOLO (AGPL-3.0 under
  the upstream open-source terms), PyTorch and torchvision (BSD-style
  licences with component-specific terms). Model rights must be checked
  separately. https://www.ultralytics.com/license
  https://github.com/pytorch/pytorch/blob/main/LICENSE
  https://github.com/pytorch/vision/blob/main/LICENSE
* Windows CUDA builds include NVIDIA runtime libraries. NVIDIA SDK and
  cuDNN terms, including redistribution limits, continue to apply.
  https://docs.nvidia.com/cuda/eula/index.html
  https://docs.nvidia.com/deeplearning/cudnn/backend/latest/reference/eula.html
* PyInstaller packages the applications under its GPL licence with a
  bootloader exception. This does not override the terms of bundled libraries.
  https://pyinstaller.org/en/stable/license.html

## Video and numerical dependencies

The application loads libmpv and invokes FFmpeg and FFprobe. The Windows
CUDA 0.78 build identifies media runtime runtime-ci-18. The runtime uses
mpv v0.41.0 with GPL features and FFmpeg n8.1.2 built with GPL support
and libx264. Do not treat this as an LGPL-only build. See runtime/licenses
and runtime/BUILD_INFO.txt in the respective binary distribution.
Matching build recipes and source revisions:
https://github.com/trhy123/annotation-reviewer-media-runtime/tree/runtime-ci-18
https://github.com/mpv-player/mpv/blob/v0.41.0/Copyright
https://ffmpeg.org/legal.html

The full source archive includes the licence texts from the Windows CUDA
media runtime in LICENSES/media, plus GPLv3 and LGPLv3 reference texts.
Runtime copies of libass, libplacebo, x264 and platform libraries keep
their own terms. PyAV and OpenCV wheels may include their own FFmpeg
libraries. Check the actual builds in addition to the external runtime.

The geometry package uses NumPy, pandas, OpenCV and Shapely. The application
and examples also use SciPy, Pillow, scikit-image, PyAV, psutil and other
packages listed in the requirements. Principal upstream terms include
BSD-style licences (NumPy, pandas, SciPy, Shapely, scikit-image, psutil,
PyAV), Apache-2.0 (modern OpenCV), the Pillow licence and LGPL terms for
GEOS. Refer to each installed distribution for its version-specific
copyright, licences and bundled third-party notices.

## Redistribution

Keep the applicable copyright, licence and warranty notices. Supply
corresponding source, including required build and installation scripts,
for covered binaries as required by their respective licences. For a
modified network application, see AGPL section 13. This inventory does not
relicense dependencies or replace required third-party source and notices.
