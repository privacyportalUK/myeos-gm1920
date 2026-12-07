#!/bin/sh
# compare-pkg.sh PKG.apk...: each file a package would install against what is on this system now.
# Prints one line per file that is not identical, and a count per package. Changes nothing.
for apk in "$@"; do
	name=$(basename "$apk" .apk)
	t=$(mktemp -d)
	apk extract --allow-untrusted --destination "$t" "$apk" > /dev/null 2>&1 || { echo "$name: cannot extract"; rm -rf "$t"; continue; }
	same=0; differ=0; missing=0; n=0
	for f in $(cd "$t" && find . \( -type f -o -type l \) | sed 's#^\./##' | grep -vE '^\.(PKGINFO|SIGN\.|pre-|post-|trigger)' | sort); do
		n=$((n + 1))
		if [ -L "$t/$f" ]; then
			if [ -L "/$f" ] && [ "$(readlink "$t/$f")" = "$(readlink "/$f")" ]; then same=$((same + 1));
			elif [ -e "/$f" ] || [ -L "/$f" ]; then differ=$((differ + 1)); echo "  DIFFERS (link) /$f -> pkg $(readlink "$t/$f") / phone $(readlink "/$f" 2>/dev/null || echo 'not a link')";
			else missing=$((missing + 1)); echo "  NOT ON PHONE (link) /$f"; fi
		elif [ ! -e "/$f" ]; then missing=$((missing + 1)); echo "  NOT ON PHONE /$f"
		elif cmp -s "$t/$f" "/$f"; then
			pm=$(stat -c %a "$t/$f"); lm=$(stat -c %a "/$f")
			[ "$pm" = "$lm" ] && same=$((same + 1)) || { differ=$((differ + 1)); echo "  MODE /$f pkg $pm phone $lm"; }
		else differ=$((differ + 1)); echo "  DIFFERS /$f (pkg $(stat -c %s "$t/$f") bytes, phone $(stat -c %s "/$f") bytes, phone file of $(date -r "/$f" +%d-%b))"
		fi
	done
	echo "$name: $n files: $same identical, $differ differ, $missing not on the phone"
	rm -rf "$t"
done
