from nix_scribe.lib.scanner import Scanner

dummy = Scanner("dummy")


@dummy.scanner()
def scan(context):
    return None
