#!/usr/bin/env python3
from pathlib import Path
import os
import stat
import subprocess
import tempfile
import unittest


PROJECT = Path(__file__).resolve().parents[1]
GUARD = PROJECT / 'rootfs/archlinuxarm/usr/local/libexec/caihong-locale-guard'
ENV_HOOK = PROJECT / 'rootfs/archlinuxarm/etc/xdg/plasma-workspace/env/10-caihong-locale-guard.sh'
ROOTFS_SCRIPT = PROJECT / 'scripts/package-archlinuxarm-rootfs.sh'


def make_fake_locale(directory: Path, output: str, exit_code: int = 0) -> None:
    data = directory / 'locale-output.txt'
    data.write_text(output)
    script = directory / 'locale'
    script.write_text(
        '#!/bin/sh\n'
        'if [ "${1:-}" = "-a" ]; then\n'
        f'  cat -- "{data}"\n'
        f'  exit {exit_code}\n'
        'fi\n'
        'exit 0\n'
    )
    script.chmod(0o755)


class CaihongLocaleGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.tmp = Path(self.temp.name)
        self.fake_bin = self.tmp / 'bin'
        self.fake_bin.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def env_with_fake_locale(self, locales: str, exit_code: int = 0, extra: dict | None = None) -> dict:
        make_fake_locale(self.fake_bin, locales, exit_code=exit_code)
        env = {
            'PATH': f'{self.fake_bin}:{os.environ.get("PATH", "/usr/bin:/bin")}',
            'HOME': str(self.tmp / 'home'),
        }
        if extra:
            env.update(extra)
        return env

    def test_drops_ungenerated_lc_telephone_and_preserves_valid_entries(self):
        rc = self.tmp / 'plasma-localerc'
        rc.write_text(
            '[Formats]\n'
            'LANG=en_US.UTF-8\n'
            'LC_TELEPHONE=vi_VN.UTF-8\n'
            'LC_TIME=C.UTF-8\n'
            '\n'
            '[Translations]\n'
            'LANGUAGE=en_US:vi\n'
        )
        rc.chmod(0o600)
        env = self.env_with_fake_locale('C\nC.utf8\nen_US.utf8\nPOSIX\n')

        res = subprocess.run(
            [str(GUARD), '--sanitize-plasma-localerc', str(rc)],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(res.stdout, '')
        self.assertIn('LC_TELEPHONE=vi_VN.UTF-8', res.stderr)
        self.assertEqual(
            rc.read_text(),
            '[Formats]\n'
            'LANG=en_US.UTF-8\n'
            'LC_TIME=C.UTF-8\n'
            '\n'
            '[Translations]\n'
            'LANGUAGE=en_US:vi\n',
        )
        self.assertEqual(stat.S_IMODE(rc.stat().st_mode), 0o600)

    def test_leaves_file_untouched_when_locale_is_generated(self):
        rc = self.tmp / 'plasma-localerc'
        original = (
            '[Formats]\n'
            'LANG=en_US.UTF-8\n'
            'LC_TELEPHONE=vi_VN.UTF-8\n'
            'LC_NUMERIC=sr_RS.UTF-8@latin\n'
            'LC_MONETARY=en_US.ISO-8859-1\n'
        )
        rc.write_text(original)
        before_ino = rc.stat().st_ino
        env = self.env_with_fake_locale(
            'C\nC.utf8\nen_US.iso88591\nen_US.utf8\nPOSIX\nsr_RS.utf8@latin\nvi_VN.utf8\n'
        )

        res = subprocess.run(
            [str(GUARD), '--sanitize-plasma-localerc', str(rc)],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(res.stdout, '')
        self.assertEqual(res.stderr, '')
        self.assertEqual(rc.read_text(), original)
        self.assertEqual(rc.stat().st_ino, before_ino)

    def test_fail_open_when_locale_command_fails_or_returns_empty(self):
        rc = self.tmp / 'plasma-localerc'
        original = '[Formats]\nLANG=en_US.UTF-8\nLC_TELEPHONE=vi_VN.UTF-8\n'
        rc.write_text(original)
        env = self.env_with_fake_locale('', exit_code=1)

        res = subprocess.run(
            [str(GUARD), '--sanitize-plasma-localerc', str(rc)],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(res.stdout, '')
        self.assertEqual(rc.read_text(), original)

    def test_skips_symlink_plasma_localerc(self):
        target = self.tmp / 'managed-localerc'
        original = '[Formats]\nLC_TELEPHONE=vi_VN.UTF-8\n'
        target.write_text(original)
        link = self.tmp / 'plasma-localerc'
        link.symlink_to(target)
        env = self.env_with_fake_locale('C\nC.utf8\nen_US.utf8\nPOSIX\n')

        subprocess.run(
            [str(GUARD), '--sanitize-plasma-localerc', str(link)],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertTrue(link.is_symlink())
        self.assertEqual(target.read_text(), original)

    def test_check_env_overrides_invalid_lc_vars_with_valid_fallback(self):
        env = self.env_with_fake_locale(
            'C\nC.utf8\nen_US.utf8\nPOSIX\n',
            extra={
                'LANG': 'en_US.UTF-8',
                'LC_TELEPHONE': 'vi_VN.UTF-8',
                'LC_TIME': 'C.UTF-8',
            },
        )
        res = subprocess.run(
            [str(GUARD), '--check-env'],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(res.stdout, "export LC_TELEPHONE='en_US.UTF-8'\n")
        self.assertIn('LC_TELEPHONE=vi_VN.UTF-8', res.stderr)

    def test_check_env_replaces_invalid_lang_with_available_utf8_fallback(self):
        env = self.env_with_fake_locale(
            'C\nC.utf8\nen_US.utf8\nPOSIX\n',
            extra={'LANG': 'xx_XX.UTF-8'},
        )
        res = subprocess.run(
            [str(GUARD), '--check-env'],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(res.stdout, "export LANG='en_US.UTF-8'\n")

    def test_end_to_end_real_glibc_setlocale_recovers_after_guard(self):
        """Simulate startplasma-wayland running env hook then loading plasma-localerc."""
        cfg_dir = self.tmp / 'xdg-config'
        cfg_dir.mkdir()
        rc = cfg_dir / 'plasma-localerc'
        rc.write_text('[Formats]\nLANG=en_US.UTF-8\nLC_TELEPHONE=zz_ZZ.UTF-8\n')

        # Confirm real glibc fails with zz_ZZ.UTF-8 before sanitization
        broken_env = dict(os.environ)
        broken_env['LANG'] = 'C.UTF-8'
        broken_env['LC_TELEPHONE'] = 'zz_ZZ.UTF-8'
        broken = subprocess.run(
            ['python3', '-c', 'import locale; locale.setlocale(locale.LC_ALL, "")'],
            env=broken_env,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(broken.returncode, 0)

        # Run guard against real system `locale -a`, then simulate runStartupConfig()
        guard_env = {
            'PATH': os.environ.get('PATH', '/usr/bin:/bin'),
            'HOME': str(self.tmp),
            'XDG_CONFIG_HOME': str(cfg_dir),
            'LANG': 'C.UTF-8',
            'LC_TELEPHONE': 'zz_ZZ.UTF-8',
        }
        subprocess.run(
            [str(GUARD), '--sanitize-plasma-localerc'],
            env=guard_env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertNotIn('LC_TELEPHONE', rc.read_text())

        # Verify env-hook script produces zero stdout (required by plasma-sourceenv.sh)
        hook_cmd = (
            f'set -eu; '
            f'if [ -x "{GUARD}" ]; then '
            f'"{GUARD}" --sanitize-plasma-localerc >/dev/null || true; '
            f'_out=$("{GUARD}" --check-env || true); '
            f'if [ -n "$_out" ]; then eval "$_out"; fi; '
            f'unset _out; '
            f'fi; '
            f'python3 -c \'import locale; locale.setlocale(locale.LC_ALL, "")\''
        )
        res = subprocess.run(
            ['/bin/sh', '-c', hook_cmd],
            env=guard_env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(res.stdout, '')
        self.assertIn('zz_ZZ.UTF-8', res.stderr)

    def test_env_hook_is_posix_clean_and_references_guard(self):
        hook = ENV_HOOK.read_text()
        self.assertIn('/usr/local/libexec/caihong-locale-guard', hook)
        self.assertIn('--sanitize-plasma-localerc >/dev/null', hook)
        self.assertIn('--check-env', hook)
        subprocess.run(['/bin/sh', '-n', str(ENV_HOOK)], check=True)
        subprocess.run(['/bin/sh', '-n', str(GUARD)], check=True)

    def test_rootfs_script_locale_gen_handles_trailing_spaces_without_duplicating(self):
        script_text = ROOTFS_SCRIPT.read_text()
        self.assertIn(
            r"sed -i -E 's/^#?[[:space:]]*(en_US\.UTF-8 UTF-8)[[:space:]]*$/\1/'",
            script_text,
        )
        locale_gen = self.tmp / 'locale.gen'
        locale_gen.write_text('#de_DE.UTF-8 UTF-8  \n#en_US.UTF-8 UTF-8  \n#vi_VN UTF-8  \n')
        subprocess.run(
            [
                '/bin/sh',
                '-c',
                r'sed -i -E "s/^#?[[:space:]]*(en_US\.UTF-8 UTF-8)[[:space:]]*$/\1/" "$1" && '
                r'if ! grep -qx "en_US.UTF-8 UTF-8" "$1"; then printf "en_US.UTF-8 UTF-8\n" >> "$1"; fi',
                '--',
                str(locale_gen),
            ],
            check=True,
        )
        lines = locale_gen.read_text().splitlines()
        self.assertEqual(lines.count('en_US.UTF-8 UTF-8'), 1)
        self.assertEqual(
            [line for line in lines if 'en_US.UTF-8 UTF-8' in line],
            ['en_US.UTF-8 UTF-8'],
        )


if __name__ == '__main__':
    unittest.main()
