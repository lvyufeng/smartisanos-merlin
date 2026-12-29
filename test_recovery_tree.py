#!/usr/bin/env python3
"""Offline tests for recovery_tree.recovery_mounts."""

import unittest

from recovery_tree import recovery_mounts


MATCHING = (
    "TARGET_BOARD_PLATFORM := mt6768\n"
    "BOARD_RECOVERYIMAGE_PARTITION_SIZE := 67108864\n"
)
EXPECTED = "TW_SKIP_ADDITIONAL_FSTAB := true"


class RecoveryMountsTest(unittest.TestCase):
    def test_default_preserves_matching_tree(self):
        self.assertEqual(recovery_mounts(MATCHING), MATCHING)
        self.assertEqual(
            recovery_mounts(MATCHING, skip_additional_fstab=False), MATCHING
        )
        text = MATCHING + "TW_SKIP_ADDITIONAL_FSTAB := false\n# keep\n"
        self.assertEqual(recovery_mounts(text), text)
        self.assertEqual(recovery_mounts(text, False), text)

    def test_opt_in_appends_once_and_is_idempotent(self):
        text = MATCHING + "# keep\n"
        once = recovery_mounts(text, True)
        self.assertEqual(once, text + EXPECTED + "\n")
        self.assertEqual(once.count("TW_SKIP_ADDITIONAL_FSTAB"), 1)
        self.assertEqual(recovery_mounts(once, True), once)

    def test_opt_in_replaces_existing_setting(self):
        text = "TW_SKIP_ADDITIONAL_FSTAB ?= false\n" + MATCHING
        expected = MATCHING + EXPECTED + "\n"
        self.assertEqual(recovery_mounts(text, True), expected)
        self.assertEqual(recovery_mounts(expected, True), expected)

    def test_line_endings_and_missing_final_newline(self):
        crlf = MATCHING.replace("\n", "\r\n")
        cr = MATCHING.replace("\n", "\r")
        no_eol = MATCHING.rstrip("\n")
        cases = (
            (MATCHING, MATCHING + EXPECTED + "\n"),
            (crlf, crlf + EXPECTED + "\r\n"),
            (cr, cr + EXPECTED + "\r"),
            (no_eol, no_eol + "\n" + EXPECTED + "\n"),
        )
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(recovery_mounts(text, True), expected)
                self.assertEqual(recovery_mounts(expected, True), expected)

    def test_non_matching_trees_are_unchanged(self):
        texts = (
            "",
            MATCHING.replace("mt6768", "mt6767"),
            MATCHING.replace("67108864", "33554432"),
            "TARGET_BOARD_PLATFORM := mt6768\n",
            "BOARD_RECOVERYIMAGE_PARTITION_SIZE := 67108864\n",
            "# TARGET_BOARD_PLATFORM := mt6768\n"
            "# BOARD_RECOVERYIMAGE_PARTITION_SIZE := 67108864\n",
            MATCHING + "TARGET_BOARD_PLATFORM := mt6767\n",
            MATCHING.replace("mt6768", "mt6767")
            + "TW_SKIP_ADDITIONAL_FSTAB := false\n",
        )
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(recovery_mounts(text, True), text)
