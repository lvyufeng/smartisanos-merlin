import unittest
import compose

OLD = "media.settings.xml=/vendor/etc/media_profiles_vendor.xml"
NEW = "media.settings.xml=/vendor/etc/media_profiles_V1_0.xml"

class MerlinMediaProfilesTests(unittest.TestCase):
    def test_lf_exact_lines_only_no_final_newline(self):
        src = "\n".join([
            "# " + OLD,
            OLD,
            " " + OLD,
            OLD + " ",
            OLD + ".bak",
            "media.settings.xml.extra=/vendor/etc/media_profiles_vendor.xml",
            "media.settings.xml=/vendor/etc/media_profiles_other.xml",
            NEW,
            OLD,
            "other=value",
        ])
        self.assertEqual(compose.merlin_media_profiles(src), "\n".join([
            "# " + OLD,
            NEW,
            " " + OLD,
            OLD + " ",
            OLD + ".bak",
            "media.settings.xml.extra=/vendor/etc/media_profiles_vendor.xml",
            "media.settings.xml=/vendor/etc/media_profiles_other.xml",
            NEW,
            NEW,
            "other=value",
        ]))

    def test_crlf_and_mixed_newlines_preserved_with_final_newline(self):
        src = OLD + "\r\n" + OLD + "\n" + NEW + "\r\n"
        expected = NEW + "\r\n" + NEW + "\n" + NEW + "\r\n"
        self.assertEqual(compose.merlin_media_profiles(src), expected)

    def test_empty_and_missing_key_unchanged(self):
        self.assertEqual(compose.merlin_media_profiles(""), "")
        text = "# " + OLD + "\n" + OLD + "=extra\n" + NEW
        self.assertEqual(compose.merlin_media_profiles(text), text)

    def test_idempotent(self):
        once = compose.merlin_media_profiles(OLD + "\r\n" + OLD + "\n# x")
        self.assertEqual(compose.merlin_media_profiles(once), once)
        self.assertEqual(once, NEW + "\r\n" + NEW + "\n# x")

if __name__ == "__main__":
    unittest.main()
