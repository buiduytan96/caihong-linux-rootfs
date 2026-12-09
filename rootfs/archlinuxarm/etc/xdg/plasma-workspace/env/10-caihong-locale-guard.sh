# SPDX-License-Identifier: GPL-2.0-only
# shellcheck shell=sh
# Guard KDE Plasma startup against ungenerated locales written to
# ~/.config/plasma-localerc or inherited from the login environment.
if [ -x /usr/local/libexec/caihong-locale-guard ]; then
	/usr/local/libexec/caihong-locale-guard --sanitize-plasma-localerc >/dev/null || true
	_caihong_locale_exports=$(/usr/local/libexec/caihong-locale-guard --check-env || true)
	if [ -n "$_caihong_locale_exports" ]; then
		eval "$_caihong_locale_exports"
	fi
	unset _caihong_locale_exports
fi
