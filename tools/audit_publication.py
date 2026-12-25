# SPDX-License-Identifier: GPL-2.0-or-later
"""Check the explicitly reviewed source inventory and every reachable Git blob.

This is a guard against unintended additions, not a license/copyright oracle.
--refresh-manifest is for maintainers after manual content/provenance review.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = 'publication-manifest.json'
FILES = {'tools/service_z9_mcu.py', 'docs/build.md', 'tools/z9_primary_gate_input.py', 'qemu/nikon-raw-pixels.h', 'tools/mcu_frames.py', 'tools/probe.py', 'docs/firmware.md', 'tools/observe_serial_channel.py', 'tools/interactive.html', 'tools/smoke_qemu.py', 'tools/init_table_input.py', 'tools/z9_global1_boundary_input.py', 'tools/guest.py', 'tools/probe_adc_capture.py', 'tools/probe_tasks.py', 'tools/receive_mcu_tx.py', 'tools/service_serial8.py', 'tools/z9_processing_index_input.py', 'tools/make_cmos.py', 'requirements.txt', 'docs/publication.md', 'docs/testing.md', 'tools/observe_z9_state8.py', 'docs/research-notes.md', '.gitattributes', 'tools/parameter_input.py', 'tools/guest_transport.py', 'tools/audit_publication.py', 'docs/usage.md', 'NOTICE.md', 'tools/deliver_mcu_frame.py', 'LICENSES/QEMU-LICENSE.txt', 'README.md', 'README.zh-CN.md', 'tools/boot.py', 'tools/model-properties.json', 'tools/run.py', 'qemu/prepare_source.py', '.github/workflows/ci.yml', 'COPYING', 'tests/test_inputs.py', 'docs/debugging.md', 'tools/build.py', 'tools/probe_graphics_image.py', 'qemu/nikon-z9-lab.c', 'tools/z9_sequence_resource_input.py', '.gitignore', 'tests/test_pixels.c', 'docs/architecture.md', 'CONTRIBUTING.md', 'tests/run.sh', 'qemu/nikon-z9-pixels.h'}
FILES.add('docs/TODO.md')
FILES.update({'tests/test_z8_d980_internal.py', 'docs/z8-d980-internal.md'})
FILES.add('docs/z8-raw-runtime.md')
FILES.add('docs/verification/raw-single-20261012.json')
FILES.update({'tests/test_z8_serial5_config.py', 'docs/z8-serial5-config.md'})
FILES.update({'profiles/z8-capture-properties.json', 'tools/z8_capture_probe.py',
              'tests/test_z8_capture_probe.py', 'tools/z8_hsfc_controls.py',
              'tests/test_z8_hsfc_controls.py', 'docs/z8-capture-probe.md'})
FILES.add('tests/test_z8_display_records.py')
FILES.update({'qemu/nvme-completion-trace.patch', 'qemu/nvme-audit-state.patch',
              'tests/test_z8_nvme_trace.py', 'docs/z8-nvme-evidence.md'})
FILES.update({'tools/z8_nvme_evidence.py', 'tests/test_z8_nvme_evidence.py'})
FILES.update({'tools/z8_capture_resources.py', 'tests/test_z8_capture_resources.py',
              'docs/z8-capture-resources.md'})
FILES.update({'tools/z8_capture_pixels.py', 'tools/z8_export_nefs.py',
              'tests/test_z8_capture_pixels.py', 'tests/test_z8_export_nefs.py',
              'docs/z8-capture-evidence.md'})
IGNORED = {'.git','.local','.build','.venv','__pycache__'}
FILES.add('tools/validate_run.py')
FILES.update({'qemu/arm-service-events.patch','tools/z9_timing_input.py',
              'tools/check_service_events.py','docs/service-events.md'})
FILES.update({'profiles/z8-c311.json', 'tools/z8_bringup.py', 'tools/z8_elf.py',
              'tests/test_z8_bringup.py', 'tests/test_z8_elf.py',
              'tests/check_z8_machine.py', 'docs/z8-status.md'})
FILES.update({'profiles/z8-c311-bindings.json', 'tools/z8_boot.py', 'tools/z8_guest.py',
              'tools/z8_resources.py', 'tools/z8_run.py', 'tools/z8-interactive.html',
              'tools/z8-interactive.js', 'tests/test_z8_boot.py', 'tests/test_z8_guest.py',
              'tests/test_z8_resources.py', 'tests/test_z8_run.py', 'tests/test_z8_syscon.py',
              'tests/test_z8_storage_control.py'})
FILES.update({'profiles/z8-c311-acceptance.json','docs/z8-battery-resources.md',
              'tests/test_z8_cancellation.py'})
FILES.update({'Start-Z8.ps1','Test-Z8.ps1','REA.ps1'})
FILES.update({'requirements-c10.txt', 'docs/z8-c10.md',
              'docs/z8-persistent-media.md', 'docs/z8-raw-precapture-chain.md',
              'qemu/nikon-persistent-media.h', 'tools/z8_native_call.py',
              'tools/z8_picture_control.py', 'tools/z8_picture_control_menu.py',
              'tools/z8_picture_control_labels.py', 'tools/z8_c10_image.py',
              'tools/z8_c10_media.py', 'tools/z8_c10_gui.py',
              'tools/z8_c10_acceptance.py', 'tests/test_z8_native_call.py',
              'tests/test_z8_picture_control.py', 'tests/test_z8_picture_control_menu.py',
              'tests/test_z8_picture_control_labels.py', 'tests/test_z8_c10_image.py',
              'tests/test_z8_c10_media.py', 'tests/test_z8_c10_gui.py',
              'tests/test_z8_c10_acceptance.py', 'tests/test_z8_persistent_media.py'})
FILES.update({'tools/z8_c10_memory.py', 'tests/test_z8_c10_memory.py'})
FILES.update({'tools/z8_task_context.py', 'tests/test_z8_task_context.py',
              'tools/z8_picture_control_list.py', 'tests/test_z8_picture_control_list.py',
              'tests/test_z8_graphics_empty.py'})
FILES.update({'tools/z8_picture_control_main_menu.py', 'tests/test_z8_picture_control_main_menu.py'})
FILES.update({'tools/z8_c10_menu_acceptance.py', 'tests/test_z8_c10_menu_acceptance.py'})
FILES.update({'tools/z8_properties.py', 'profiles/z8-model-properties.json',
              'tests/test_z8_properties.py', 'docs/z8-parameters.md'})
FILES.update({'tests/test_build.py', 'docs/research-progress.md'})
FILES.update({'docs/z8-raw-next.md', 'docs/verification/slots-20261012.json'})
FILES.update({'docs/z8-c32.md', 'tools/z8_slots_acceptance.py',
              'tools/z8_slots_core.py', 'tools/z8_slots_image.py',
              'tools/z8_slots_imenu.py', 'tools/z8_slots_labels.py',
              'tools/z8_slots_layout.py', 'tools/z8_slots_main_menu.py',
              'tools/z8_slots_mapping.py', 'tools/z8_slots_media.py',
              'tests/test_z8_slots_core.py', 'tests/test_z8_slots_gui.py',
              'tests/test_z8_slots_image.py', 'tests/test_z8_slots_layout.py',
              'tests/test_z8_slots_main_menu.py', 'tests/test_z8_slots_media.py'})
FILES.update({'requirements-capture.txt', 'docs/z8-raw-foundation.md',
              'qemu/designware-dma.patch', 'qemu/nikon-sensor-tag.h',
              'qemu/nikon-z9-pcie.h', 'qemu/nikon-z9-d980.h',
              'qemu/nikon-z9-jpeg.h', 'qemu/nikon-z9-capture-nv16.h',
              'qemu/nikon-z9-thumbnail-nv16.h', 'tests/test_sensor_tag.c',
              'tests/test_capture_contracts.py', 'tools/virtual_recording_card.py',
              'tools/ccomp_command_peer.py', 'tools/capture_workflow_ready.py',
              'tools/inspect_virtual_exfat.py', 'tools/extract_virtual_exfat.py',
              'tools/private_bounded_qmp.py', 'tools/rtc_mcu_input.py',
              'profiles/z8-c311-capture.json', 'tools/z8_capture_bindings.py',
              'tools/z8_capture_readiness.py', 'tests/test_z8_capture_bindings.py',
              'tests/test_z8_capture_readiness.py', 'tools/z8_precapture_audit.py',
              'tests/test_z8_precapture_audit.py', 'docs/z8-precapture-audit.md'})
FILES.update({'docs/z8-primary-f04f-stop.md', 'tests/test_z8_f04f_stop.py'})
FILES.update({'docs/z8-1543-c0-stop.md', 'tests/test_z8_c0_stop.py'})
FILES.update({'docs/z8-writer-observer.md', 'tools/z8_writer_observer.py',
              'tools/z8_writer_integration.py', 'tools/z8_writer_code_reader.py',
              'tools/z8_writer_code_policy.py', 'tests/test_z8_writer_observer.py',
              'tests/test_z8_writer_integration.py', 'tests/test_z8_writer_code_reader.py',
              'tests/test_z8_writer_finalize.py', 'tests/test_z8_writer_capture_probe.py',
              'tests/test_z8_writer_options.py'})
FILES.update({'docs/z8-producer-journal.md', 'qemu/nikon-producer-journal.h',
              'qemu/nikon-producer-journal-qemu.h', 'tests/test_producer_journal.c',
              'tests/test_producer_journal_adapter.c', 'tests/test_producer_journal_helpers.py',
              'tests/test_producer_journal_contract.py', 'tests/test_z8_producer_journal.py'})
FILES.update({'docs/z8-d980-internal-wide.md', 'tests/test_z8_d980_wide_internal.py'})
FILES.update({'docs/z8-photo-audit.md','profiles/z8-lossless14-properties.json','tools/z8_photo_sequence.py','tools/z8_photo_audit.py',
    'tools/z8_nef_codec.py','qemu/nikon-buffer-ownership.h','qemu/nikon-expeed-lossless.h',
    'tests/test_buffer_ownership.c','tests/test_buffer_ownership_helpers.py',
    'tests/test_z8_photo_sequence.py','tests/test_z8_photo_audit.py','tests/test_z8_nef_codec.py',
    'tests/test_lossless14.py','tests/test_z8_buffer_ownership.py','tests/test_z8_lossless14.py'})
FILES.update({'docs/z8-experiment-assumptions.md', 'docs/verification/raw-research-log-20261013.md', 'docs/z8-model-split-plan.md', 'docs/z8-public-review-20261013.md'})
FILES.update({'docs/publication-checkpoint-20261015.md'})
FILES.add('docs/publication-progress-20261015.md')
# Explicitly reviewed legacy source snapshots and firmware-coupled docs retained
# in Git history; still subject to full binary/secret/license checks during
# history audit, but excluded from the live unified QEMU 11.1.1 worktree/index.
RETIRED_EXPERIMENT_AND_DOC_FILES = {
    'experiments/20261111/wave5/source/nikon-z9-pixels.h', 'experiments/20261111/wave5/source/nikon-z8-hsfc153c.h', 'experiments/20261111/wave5/source/nikon-buffer-ownership.h', 'experiments/20261111/wave5/source/nikon-z8-bank0-d980.h', 'experiments/20261111/card-hotplug/run_pull.py', 'experiments/20261111/wave5/source/nikon-z8-hlg-thumbnail.h', 'experiments/20261111/wave5/merged-prepared.patch', 'experiments/20261111/wave5/source/nikon-z8-still-hevc-codec.h', 'experiments/20261111/exmcu/native_run.py', 'experiments/20261111/wave5/source/nikon-z9-pcie.h', 'experiments/20261111/wave5/source/nikon-z8-video-ring.h', 'experiments/20261111/wave5/source/nvme-completion-trace.patch', 'experiments/20261111/wave5/source/nikon-z8-still-hevc-backend.h', 'experiments/20261111/card-hotplug/evlog.c', 'experiments/20261111/wave5/wave5.patch', 'experiments/20261111/wave5/source/nikon-bayer-packet.h', 'experiments/20261111/wave5/source/nikon-z8-input-pair.h', 'experiments/20261111/wave5/source/arm-service-events.patch', 'experiments/20261111/wave5/source/nikon-z8-hlg-pipeline-profile.h', 'experiments/20261111/wave5/source/nikon-z8-1534-reference-qemu.h', 'experiments/20261111/exmcu/host-wake.patch', 'experiments/20261111/wave5/source/nikon-z8-hlg-c1-rearm.h', 'experiments/20261111/wave5/source/nikon-z9-lab.c', 'experiments/20261111/card-hotplug/powercut.c', 'experiments/20261111/wave5/source/nikon-z8-cadence.h', 'experiments/20261111/wave5/source/nikon-z8-video-nr-empty-reset.h', 'experiments/20261111/wave5/source/nikon-z8-hevc-sps.h', 'experiments/20261111/wave5/source/nikon-z8-frame-period.h', 'experiments/20261111/wave5/source/nikon-z8-1534-reference.h', 'experiments/20261111/wave5/source/nikon-z8-lossless-u16.h', 'experiments/20261111/wave5/source/nikon-z8-still-hevc-qemu.h', 'experiments/20261111/wave5/source/nikon-z8-secondary-stop.h', 'docs/progress-20261111.md', 'experiments/20261111/wave5/source/nikon-z9-thumbnail-nv16.h', 'experiments/20261111/wave5/wave5-prepared.patch', 'experiments/20261111/wave5/source/nikon-z8-wave5-headers.h', 'experiments/20261111/wave5/source/nikon-raw-pixels.h', 'experiments/20261111/wave5/source/nikon-z8-still-hevc.h', 'experiments/20261111/wave5/source/nikon-z9-d980.h', 'experiments/20261111/wave5/source/nikon-z8-yuv-dma.h', 'experiments/20261111/wave5/source/nikon-z8-jpeg.h', 'experiments/20261111/wave5/source/nikon-persistent-media.h', 'experiments/20261111/wave5/source/nikon-z8-heif-menu-stop.h', 'experiments/20261111/wave5/source/nikon-z8-video-data.h', 'experiments/20261111/wave5/source/nikon-z8-1534-addresses.h', 'experiments/20261111/card-hotplug/chains.py', 'experiments/20261111/wave5/source/nikon-z8-photo-menu-stop.h', 'experiments/20261111/wave5/source/nikon-z8-hlg-pipeline.h', 'experiments/20261111/wave5/source/nikon-z8-yuv-wave5.h', 'experiments/20261111/wave5/source/nikon-z8-lpcm-audio.h', 'experiments/20261111/wave5/source/nikon-z8-hlg-pixels.h', 'experiments/20261111/wave5/source/nikon-sensor-tag.h', 'experiments/20261111/wave5/source/nikon-z8-hsfc-encode.h', 'experiments/20261111/card-hotplug/mmiolog.c', 'experiments/20261111/wave5/source/nikon-z8-still-hevc-pixels.h', 'experiments/20261111/wave5/source/nikon-z9-capture-nv16.h', 'experiments/20261111/wave5/source/nikon-z8-wave5.h', 'experiments/20261111/wave5/source/nikon-z9-jpeg.h', 'experiments/20261111/wave5/source/designware-dma.patch', 'experiments/20261111/wave5/source/nikon-z8-video-processing.h', 'experiments/20261111/wave5/source/nikon-z8-yuv-single.h', 'experiments/20261111/wave5/source/nikon-z9-wave5.h', 'experiments/20261111/wave5/source/nikon-z8-hsfc-pixels.h', 'experiments/20261111/wave5/source/prepare_source.py', 'experiments/20261111/card-hotplug/cfexpress-hotplug.patch', 'experiments/20261111/wave5/source/nikon-z8-packet.h', 'experiments/20261111/wave5/source/nikon-expeed-lossless.h', 'experiments/20261111/wave5/source/nikon-producer-journal-qemu.h', 'experiments/20261111/wave5/source/nikon-z8-hlg-capture.h', 'experiments/20261111/wave5/source/nikon-z8-hlg-thumbnail-pixels.h', 'experiments/20261111/wave5/source/nikon-z8-jpeg-types.h', 'experiments/20261111/wave5/source/nikon-z8-nr-properties.h', 'experiments/20261111/wave5/source/nikon-z8-photo-menu-stop-qemu.h', 'experiments/20261111/wave5/source/nikon-z8-still-hevc-photo2.h', 'experiments/20261111/card-hotplug/swaprun.py', 'experiments/20261111/exmcu/exmcu-port.patch', 'experiments/20261111/wave5/source/nikon-z8-pcie-config.h', 'experiments/20261111/wave5/source/nikon-z8-still-hevc-profile.h', 'experiments/20261111/wave5/source/nikon-z8-hsfc-decode.h', 'experiments/20261111/wave5/source/nikon-z8-video-admission.h', 'experiments/20261111/wave5/source/nikon-producer-journal.h', 'experiments/20261111/wave5/source/nikon-z8-yuv.h', 'experiments/20261111/wave5/source/nikon-z8-jpeg-sources.h', 'experiments/20261111/wave5/source/nvme-audit-state.patch', 'experiments/20261111/wave5/source/nikon-z8-nr-identity-properties.h', 'experiments/20261111/wave5/source/nikon-wave5-codec.h', 'experiments/20261111/wave5/source/nikon-z8-heif-menu-stop-qemu.h', 'experiments/20261111/export-manifest.json', 'experiments/20261111/wave5/source/nikon-z8-hlg-pipeline-pixels.h', 'experiments/20261111/card-hotplug/irqmap.c', 'experiments/20261111/wave5/source/nikon-z8-hlg-jpeg-bank1.h',
    'docs/features-and-usage.md', 'docs/features-and-usage.zh-CN.md',
    'experiments/20261111/v36/README.md', 'experiments/20261111/v36/build-v36.log', 'experiments/20261111/v36/chain-v36.log', 'experiments/20261111/v36/identities.json', 'experiments/20261111/v36/reproduction-check.json', 'experiments/20261111/v36/verification.json', 'experiments/20261111/v36/verify_local.py',
    'experiments/20261111/v36/from-stock-reconstruction.json', 'experiments/20261111/v36/from-stock/README.md', 'experiments/20261111/v36/from-stock/video_track_orientation.py', 'experiments/20261111/v36/from-stock/z8_orientation.py', 'experiments/20261111/v36/from-stock/z8_orientation_unlock.py', 'experiments/20261111/v36/from-stock/z8_slots_core.py', 'experiments/20261111/v36/from-stock/z8_slots_image.py', 'experiments/20261111/v36/from-stock/z8_slots_imenu.py', 'experiments/20261111/v36/from-stock/z8_slots_labels.py', 'experiments/20261111/v36/from-stock/z8_slots_layout.py', 'experiments/20261111/v36/from-stock/z8_slots_main_menu.py', 'experiments/20261111/v36/from-stock/z8_video.py', 'experiments/20261111/v36/from-stock/z8_video_file_rotation.py', 'experiments/20261111/v36/from-stock/z8_video_layout.py',
    'experiments/20261114/portrait-full/README.md', 'experiments/20261114/portrait-full/build_overlay.py', 'experiments/20261114/portrait-full/check_blank_zone.py', 'experiments/20261114/portrait-full/check_overlaps.py', 'experiments/20261114/portrait-full/driver_hist_patch.py', 'experiments/20261114/portrait-full/driver_interactive_patch.py', 'experiments/20261114/portrait-full/histogram_portrait_fix.py', 'experiments/20261114/portrait-full/qemu_histogram_lab.py', 'experiments/20261114/portrait-full/video_layout_v2.py',
    'requirements-c10.txt', 'docs/TODO.md', 'docs/z8-c10.md', 'docs/z8-c32.md',
    'docs/publication-progress-20261015.md', 'docs/verification/slots-20261012.json',
    'tools/z8_c10_acceptance.py', 'tools/z8_c10_gui.py', 'tools/z8_c10_image.py',
    'tools/z8_c10_media.py', 'tools/z8_c10_memory.py', 'tools/z8_c10_menu_acceptance.py',
    'tools/z8_picture_control.py', 'tools/z8_picture_control_labels.py',
    'tools/z8_picture_control_list.py', 'tools/z8_picture_control_main_menu.py',
    'tools/z8_picture_control_menu.py', 'tools/z8_slots_acceptance.py',
    'tools/z8_slots_core.py', 'tools/z8_slots_image.py', 'tools/z8_slots_imenu.py',
    'tools/z8_slots_labels.py', 'tools/z8_slots_layout.py', 'tools/z8_slots_main_menu.py',
    'tools/z8_slots_mapping.py', 'tools/z8_slots_media.py',
    'tests/test_z8_c10_acceptance.py', 'tests/test_z8_c10_gui.py',
    'tests/test_z8_c10_image.py', 'tests/test_z8_c10_media.py',
    'tests/test_z8_c10_memory.py', 'tests/test_z8_c10_menu_acceptance.py',
    'tests/test_z8_picture_control.py', 'tests/test_z8_picture_control_labels.py',
    'tests/test_z8_picture_control_list.py', 'tests/test_z8_picture_control_main_menu.py',
    'tests/test_z8_picture_control_menu.py', 'tests/test_z8_slots_core.py',
    'tests/test_z8_slots_gui.py', 'tests/test_z8_slots_image.py',
    'tests/test_z8_slots_layout.py', 'tests/test_z8_slots_main_menu.py',
    'tests/test_z8_slots_media.py',
}
DOC_IMAGES = {
    'docs/images/evf-viewfinder.png',
    'docs/images/liveview-lcd.png',
    'docs/images/menu-photo.png',
    'docs/images/playback-photo.png',
    'docs/images/raw-recording.png',
    'docs/images/web-console.png',
}
RETIRED_DOC_IMAGES = {
    'docs/images/c64-slot-list.png',
    'docs/images/c64-summary.png',
    'docs/images/portrait-video-rec.png',
    'docs/images/v71-filmsim-4case-proof.png',
    'docs/images/v71-filmsim-bottom-en.png',
    'docs/images/v71-filmsim-bottom-zh.png',
    'docs/images/v71-filmsim-hdf-picker-en.png',
    'docs/images/v71-filmsim-hdf-picker-zh.png',
    'docs/images/v71-filmsim-style-picker-en.png',
    'docs/images/v71-filmsim-style-picker-zh.png',
    'docs/images/v71-filmsim-top-en.png',
    'docs/images/v71-filmsim-top-zh.png',
    'docs/images/v71-plugin-manager-en.png',
    'docs/images/v71-plugin-manager-zh.png',
    'docs/images/v71-portrait-wlm-en.png',
    'docs/images/v71-portrait-wlm-zh.png',
    'docs/images/v71-setup-plugin-manager-en.png',
    'docs/images/v71-setup-plugin-manager-zh.png',
    'docs/images/v71-slotcard-en.png',
    'docs/images/v71-slotcard-zh.png',
    'docs/images/v717-fenestra-home-en.png',
    'docs/images/v717-fenestra-home-zh.png',
    'docs/images/v717-filmsim-debug-en.png',
    'docs/images/v717-filmsim-debug-zh.png',
    'docs/images/v717-filmsim-root-en.png',
    'docs/images/v717-filmsim-root-zh.png',
    'docs/images/v717-livephoto-root-en.png',
    'docs/images/v717-livephoto-root-zh.png',
    'docs/images/v717-lut-categories-en.png',
    'docs/images/v717-lut-categories-zh.png',
    'docs/images/v717-lut-list-en.png',
    'docs/images/v717-lut-list-zh.png',
    'docs/images/v717-lut-liveview-active.png',
    'docs/images/v717-lut-loaded-en.png',
    'docs/images/v717-lut-loaded-zh.png',
    'docs/images/v717-lut-photo-menu-en.png',
    'docs/images/v717-lut-photo-menu-zh.png',
    'docs/images/v717-lut-plugin-root-en.png',
    'docs/images/v717-lut-plugin-root-zh.png',
    'docs/images/v717-plugin-manager-5wlm-en.png',
    'docs/images/v717-plugin-manager-5wlm-zh.png',
    'docs/images/v717-xm6-diag-zh.png',
}
FILES.update(DOC_IMAGES)
# Explicitly reviewed retired legacy QEMU source & prototype test paths retained
# in Git history; still subject to full binary/secret/license checks during
# history audit, but excluded from the live unified QEMU 11.1.1 worktree/index.
RETIRED_LEGACY_FILES = {
    'qemu/arm-service-events.patch',
    'qemu/designware-dma.patch',
    'qemu/nikon-buffer-ownership.h',
    'qemu/nikon-persistent-media.h',
    'qemu/nikon-producer-journal-qemu.h',
    'qemu/nikon-producer-journal.h',
    'qemu/nikon-raw-pixels.h',
    'qemu/nikon-sensor-tag.h',
    'qemu/nikon-z9-capture-nv16.h',
    'qemu/nikon-z9-d980.h',
    'qemu/nikon-z9-jpeg.h',
    'qemu/nikon-z9-lab.c',
    'qemu/nikon-z9-pcie.h',
    'qemu/nikon-z9-pixels.h',
    'qemu/nikon-z9-thumbnail-nv16.h',
    'qemu/nvme-audit-state.patch',
    'qemu/nvme-completion-trace.patch',
    'tests/test_buffer_ownership.c',
    'tests/test_buffer_ownership_helpers.py',
    'tests/test_producer_journal.c',
    'tests/test_producer_journal_adapter.c',
    'tests/test_producer_journal_contract.py',
    'tests/test_producer_journal_helpers.py',
    'tests/test_sensor_tag.c',
    'tests/test_z8_buffer_ownership.py',
    'tests/test_z8_c0_stop.py',
    'tests/test_z8_d980_internal.py',
    'tests/test_z8_d980_wide_internal.py',
    'tests/test_z8_f04f_stop.py',
    'tests/test_z8_lossless14.py',
    'tests/test_z8_producer_journal.py',
    'tests/test_z8_serial5_config.py',
} | RETIRED_EXPERIMENT_AND_DOC_FILES
FILES -= RETIRED_LEGACY_FILES
FILES.update({'tools/z8_guest_crash.py', 'tests/test_z8_guest_crash.py'})
# Explicitly reviewed unified QEMU 11.1.1 stack (WonderLantern/z8-qemu base +
# Z63 EXPEED 7 peripheral ports + Dynamic Bayer + Host AI Bridge + lab/ + plugins/).
FILES.update({
    'lab/README.md',
    'lab/README.zh-CN.md',
    'lab/bayer_feed.py',
    'lab/exfat_card.py',
    'lab/start_lab.sh',
    'lab/web/app.js',
    'lab/web/index.html',
    'lab/web/style.css',
    'lab/z8_lab.py',
    'lab/z8_ptp_client.py',
    'plugins/README.md',
    'plugins/build.py',
    'plugins/z8trace.c',
    'qemu/apply_unified_11.py',
    'qemu/nikon-expeed-capture-pool.h',
    'qemu/nikon-expeed-correction.h',
    'qemu/nikon-expeed-dsp-boot.h',
    'qemu/nikon-expeed-main-output.h',
    'qemu/nikon-expeed-motion.h',
    'qemu/nikon-expeed-programmed-clock.h',
    'qemu/nikon-expeed-video-preview.h',
    'qemu/nikon-he-forward.inc',
    'qemu/nikon-he-public/LICENSE.CDDL',
    'qemu/nikon-he-public/LICENSE.LGPL',
    'qemu/nikon-he-public/nikon_he_bayer.cpp',
    'qemu/nikon-he-public/nikon_he_bayer.h',
    'qemu/nikon-he-public/nikon_he_bit_reader.cpp',
    'qemu/nikon-he-public/nikon_he_bit_reader.h',
    'qemu/nikon-he-public/nikon_he_coefficient_decode.cpp',
    'qemu/nikon-he-public/nikon_he_coefficient_decode.h',
    'qemu/nikon-he-public/nikon_he_decode.cpp',
    'qemu/nikon-he-public/nikon_he_decode.h',
    'qemu/nikon-he-public/nikon_he_dequantize.cpp',
    'qemu/nikon-he-public/nikon_he_dequantize.h',
    'qemu/nikon-he-public/nikon_he_gcli_decode.cpp',
    'qemu/nikon-he-public/nikon_he_gcli_decode.h',
    'qemu/nikon-he-public/nikon_he_gtli_table.cpp',
    'qemu/nikon-he-public/nikon_he_gtli_table.h',
    'qemu/nikon-he-public/nikon_he_idwt_horizontal.cpp',
    'qemu/nikon-he-public/nikon_he_idwt_horizontal.h',
    'qemu/nikon-he-public/nikon_he_idwt_vertical.cpp',
    'qemu/nikon-he-public/nikon_he_idwt_vertical.h',
    'qemu/nikon-he-public/nikon_he_iqx_iqp_lut_data.h',
    'qemu/nikon-he-public/nikon_he_picture_header.cpp',
    'qemu/nikon-he-public/nikon_he_picture_header.h',
    'qemu/nikon-he-public/nikon_he_precinct_decode.cpp',
    'qemu/nikon-he-public/nikon_he_precinct_decode.h',
    'qemu/nikon-he-public/nikon_he_precinct_header.cpp',
    'qemu/nikon-he-public/nikon_he_precinct_header.h',
    'qemu/nikon-he-public/nikon_he_predecessor.cpp',
    'qemu/nikon-he-public/nikon_he_predecessor.h',
    'qemu/nikon-he-public/nikon_he_predict_lut.cpp',
    'qemu/nikon-he-public/nikon_he_predict_lut.h',
    'qemu/nikon-he-public/nikon_he_subband_config.cpp',
    'qemu/nikon-he-public/nikon_he_subband_config.h',
    'qemu/nikon-he-public/nikon_he_tile.cpp',
    'qemu/nikon-he-public/nikon_he_tile.h',
    'qemu/nikon-he-public/runtime-source-receipt.json',
    'qemu/nikon-he-public/source-receipt.json',
    'qemu/nikon-he-runtime.cpp',
    'qemu/nikon-he-runtime.h',
    'qemu/nikon-wave5-codec.h',
    'qemu/nikon-wave5-decode.h',
    'qemu/nikon-z8-audio-tx.h',
    'qemu/nikon-z8-capture-nv16.h',
    'qemu/nikon-z8-d980.h',
    'qemu/nikon-z8-jpeg-reset.h',
    'qemu/nikon-z8-jpeg.h',
    'qemu/nikon-z8-jpegdec.h',
    'qemu/nikon-z8-lab.c',
    'qemu/nikon-z8-liveview-buffers.h',
    'qemu/nikon-z8-liveview-jpeg.h',
    'qemu/nikon-z8-lossless.h',
    'qemu/nikon-z8-mcu-adc.h',
    'qemu/nikon-z8-mcu.h',
    'qemu/nikon-z8-pcie.h',
    'qemu/nikon-z8-pixels.h',
    'qemu/nikon-z8-playback.h',
    'qemu/nikon-z8-raw-pixels.h',
    'qemu/nikon-z8-source-ram.h',
    'qemu/nikon-z8-stm32.h',
    'qemu/nikon-z8-thumbnail-nv16.h',
    'qemu/nikon-z8-toplcd.h',
    'qemu/nikon-z8-video-raw.h',
    'qemu/nikon-z8-wave5.h',
    'qemu/overlay/nikon-z8-dwc3.h',
    'qemu/overlay/nikon-z8-dynamic-bayer.h',
    'qemu/overlay/nikon-z8-imu.h',
    'qemu/overlay/nikon-z8-lens.h',
    'qemu/overlay/nikon-z8-scanout-live.h',
    'qemu/overlay/nikon-z8-usb.h',
    'qemu/overlay/nikon-z8-usbhost.h',
    'qemu/qemu-core/hw/misc/stm32f4xx_exti.c',
    'qemu/qemu-core/hw/timer/stm32f2xx_timer.c',
    'qemu/qemu-core/include/hw/misc/stm32f4xx_exti.h',
    'qemu/qemu-core/include/hw/timer/stm32f2xx_timer.h',
    'qemu/qemu-core/sources.json',
    'tests/test_unified_11_qemu.py',
    'tests/test_unified_11_units.py',
})
SECRET_PATTERNS = [
    re.compile(r'gh[opusr]_[A-Za-z0-9]{30,}'),
    re.compile(r'github_pat_[A-Za-z0-9_]{30,}'),
    re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'),
]

def validate(path, data, *, history=False):
    if path in DOC_IMAGES or (history and path in RETIRED_DOC_IMAGES):
        if len(data) > 512 * 1024 or not data.startswith(b'\x89PNG\r\n\x1a\n'):
            raise ValueError('Invalid reviewed documentation PNG: ' + path)
        return hashlib.sha256(data).hexdigest()
    # Hash canonical Git text without rewriting CRLF source working copies.
    data = data.replace(b'\r\n', b'\n')
    allowed = (FILES | RETIRED_LEGACY_FILES | {MANIFEST}) if history else (FILES | {MANIFEST})
    if path not in allowed: raise ValueError('Unreviewed public path: '+path)
    # Reviewed functional capture/peripheral code grows the single board model.
    # All other files retain the 512-KiB ceiling; binary/hex guards still apply.
    max_bytes = (
        2*1024*1024 if path in ('qemu/nikon-z8-lab.c', 'experiments/20261111/wave5/source/nikon-z9-lab.c')
        else 896*1024 if path == 'qemu/nikon-z9-lab.c'
        else 512*1024
    )
    if len(data) > max_bytes or b'\0' in data: raise ValueError('Unexpected binary/large content: '+path)
    text = data.decode('utf-8')
    if any(pattern.search(text) for pattern in SECRET_PATTERNS): raise ValueError('Credential pattern in '+path)
    if re.search(r"['\"][0-9a-fA-F]{512,}['\"]",text): raise ValueError('Large embedded hex data needs review: '+path)
    if path.startswith('qemu/nikon-he-public/') and path.endswith(('.h', '.cpp')):
        if 'GNU LESSER GENERAL PUBLIC LICENSE' not in text[:700]:
            raise ValueError('Missing upstream LibRaw license header: ' + path)
    elif path.startswith('qemu/qemu-core/') and path.endswith(('.c', '.h')):
        if 'Permission is hereby granted' not in text[:600]:
            raise ValueError('Missing upstream QEMU MIT license header: ' + path)
    elif path.endswith(('.py','.c','.h','.sh')) and 'SPDX-License-Identifier: GPL-2.0-or-later' not in text[:450]:
        raise ValueError('Missing source license: '+path)
    return hashlib.sha256(data).hexdigest()

def git(*args):
    return subprocess.check_output(['git',*args],cwd=ROOT)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--refresh-manifest',action='store_true')
    a = p.parse_args()
    discovered = set()
    for directory,dirs,files in os.walk(ROOT):
        dirs[:] = [name for name in dirs if name not in IGNORED]
        for name in files:
            if name == '.git': continue  # Linked worktrees use a metadata file.
            path = Path(directory)/name
            if path.is_symlink(): raise ValueError('Symlink in public tree: '+str(path))
            discovered.add(path.relative_to(ROOT).as_posix())
    if discovered - {MANIFEST} != FILES:
        raise ValueError('Inventory differs: '+str({'extra':sorted(discovered-FILES-{MANIFEST}),'missing':sorted(FILES-discovered)}))
    hashes = {name:validate(name,(ROOT/name).read_bytes()) for name in sorted(FILES)}
    if a.refresh_manifest:
        (ROOT/MANIFEST).write_text(json.dumps({'schema':1,'scope':'reviewed source-only publication inventory; no runtime artifacts','files':hashes},indent=2)+'\n',encoding='utf-8',newline='\n')
    manifest = json.loads((ROOT/MANIFEST).read_text(encoding='utf-8'))
    if manifest.get('schema') != 1 or manifest.get('files') != hashes: raise ValueError('Content changed since reviewed manifest')
    validate(MANIFEST,(ROOT/MANIFEST).read_bytes())
    commits = 0; blobs = set()
    if (ROOT/'.git').exists():
        # Inspect this publication and its ancestors; audit divergent branches separately.
        refs = git('rev-list','HEAD').decode().splitlines()
        commits = len(refs)
        for ref in refs:
            tree = git('ls-tree','-rz','--full-tree',ref).split(b'\0')
            for row in tree:
                if not row: continue
                meta,name = row.split(b'\t',1)
                mode,kind,oid = meta.decode().split()
                name = name.decode('utf-8')
                if kind != 'blob' or mode not in ('100644','100755'): raise ValueError('Unexpected history object: '+name)
                if (oid,name) not in blobs:
                    validate(name,git('cat-file','blob',oid),history=True); blobs.add((oid,name))
        tracked = set()
        for row in git('ls-files','--stage','-z').split(b'\0'):
            if not row: continue
            meta,name = row.split(b'\t',1)
            mode,oid,stage = meta.decode().split()
            name = name.decode('utf-8')
            if stage != '0' or mode not in ('100644','100755'):
                raise ValueError('Unexpected index entry: '+name)
            staged_hash = validate(name,git('cat-file','blob',oid))
            if staged_hash != validate(name,(ROOT/name).read_bytes()):
                raise ValueError('Staged content differs from reviewed worktree: '+name)
            tracked.add(name)
        if tracked != FILES | {MANIFEST}: raise ValueError('Git index differs from reviewed inventory')
    print(json.dumps({'passed':True,'reviewed_files':len(hashes)+1,'history_commits':commits,'history_blobs':len(blobs),'runtime_data_excluded':True}))

if __name__ == '__main__': main()
