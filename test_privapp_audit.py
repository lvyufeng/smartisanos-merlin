"""Offline regression tests for privapp_audit.missing and trial16.deny_xml."""
import unittest
import xml.etree.ElementTree as ET

from privapp_audit import missing
from trial16 import deny_xml

ONE, TWO = "com.example.one", "com.example.two"
NORMAL, PRIV_A, PRIV_B = "android.permission.NORMAL", "android.permission.PRIV_A", "android.permission.PRIV_B"

def frame(*perms):
    out = ["N: android=http://schemas.android.com/apk/res/android (line=1)", "  E: manifest (line=2)"]
    for i, (name, level) in enumerate(perms):
        out += ["    E: permission (line={})".format(i + 3),
                '      A: android:name(0x01010003)="{}" (Raw: "{}")'.format(name, name),
                '      A: android:protectionLevel(0x01010009)={} (Raw: "{}")'.format(level, level)]
    return "\n".join(out) + "\n"

FRAMEWORK = frame((NORMAL, "0x2"), (PRIV_A, "0x12"), (PRIV_B, "0x3"))

def dump(pkg, *uses):
    return "package: %s\n" % pkg + "".join("uses-permission: name='%s'\n" % u for u in uses)

def entries(pkg, *items):
    body = "".join('<%s name="%s"/>' % item for item in items)
    return '<privapp-permissions package="%s">%s</privapp-permissions>' % (pkg, body)

class PrivappAuditTests(unittest.TestCase):
    def test_level2_is_not_privileged(self):
        self.assertEqual(missing(FRAMEWORK, [dump(ONE, NORMAL)], []), [])
        self.assertEqual(missing(frame((NORMAL, '0x2')), [dump(ONE, NORMAL)], []), [])

    def test_declared_permission_is_not_requested(self):
        apps = ["package: %s\npermission: %s\npermission: %s.CUSTOM\n" % (ONE, PRIV_A, ONE)]
        self.assertEqual(missing(FRAMEWORK, apps, []), [])

    def test_packages_do_not_cross_authorize(self):
        apps = [dump(ONE, PRIV_A), dump(TWO, PRIV_B)]
        xml = "<permissions>%s%s</permissions>" % (
            entries(ONE, ("permission", PRIV_B)), entries(TWO, ("permission", PRIV_A)))
        self.assertEqual(missing(FRAMEWORK, apps, [xml]),
                         [[ONE, PRIV_A], [TWO, PRIV_B]])

    def test_allow_and_deny_both_clear_gaps(self):
        apps = [dump(ONE, PRIV_A, PRIV_B)]
        xml = "<permissions>%s</permissions>" % entries(
            ONE, ("permission", PRIV_A), ("deny-permission", PRIV_B))
        self.assertEqual(missing(FRAMEWORK, apps, [xml]), [])

    def test_nested_xml_declarations_are_ignored(self):
        apps = [dump(ONE, PRIV_A)]
        nested = "<permissions><wrapper>%s</wrapper></permissions>" % entries(
            ONE, ("deny-permission", PRIV_A))
        self.assertEqual(missing(FRAMEWORK, apps, [nested]), [[ONE, PRIV_A]])

    def test_max_sdk_version_below_30_is_skipped(self):
        old = "package: %s\nuses-permission: name='%s' maxSdkVersion='29'\n" % (ONE, PRIV_A)
        new = "package: %s\nuses-permission: name='%s' maxSdkVersion='30'\n" % (ONE, PRIV_A)
        self.assertEqual(missing(FRAMEWORK, [old], []), [])
        self.assertEqual(missing(FRAMEWORK, [new], []), [[ONE, PRIV_A]])

    def test_empty_or_invalid_framework_raises_value_error(self):
        for framework in ("", "not xmltree", None):
            with self.assertRaises(ValueError):
                missing(framework, [], [])

    def test_invalid_deny_identifier_rejects_whole_batch(self):
        good = [ONE, PRIV_A]
        self.assertEqual(deny_xml([good, ["bad", PRIV_A]]), "")
        self.assertEqual(deny_xml([good, [TWO, "not-a-permission"]]), "")

    def test_deny_roundtrip_dedups_and_clears_missing(self):
        apps = [dump(ONE, PRIV_A, PRIV_A, PRIV_B), dump(TWO, PRIV_A)]
        gaps = missing(FRAMEWORK, apps, [])
        self.assertEqual(gaps, [[ONE, PRIV_A], [ONE, PRIV_B], [TWO, PRIV_A]])
        xml = deny_xml(gaps + [gaps[0]])
        self.assertEqual(missing(FRAMEWORK, apps, [xml]), [])
        blocks = list(ET.fromstring(xml))
        self.assertEqual(len(blocks), 2)
        tags = [child.tag for block in blocks for child in block]
        self.assertEqual(tags, ["deny-permission"] * 3)
        self.assertNotIn("<permission ", xml)

if __name__ == "__main__":
    unittest.main()
