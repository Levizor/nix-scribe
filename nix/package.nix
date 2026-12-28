{ ... }:
{
  perSystem =
    {
      pkgs,
      pythonSet,
      workspace,
      ...
    }:
    rec {
      # Build only the runtime package; workspace.deps.default also includes nix-scribe-tools.
      packages.nix-scribe =
        (pythonSet.mkVirtualEnv "nix-scribe-env" { nix-scribe-py = [ ]; }).overrideAttrs
          (old: {
            meta = (old.meta or { }) // {
              mainProgram = "nix-scribe";
            };
          });
      packages.default = packages.nix-scribe;

      apps.nix-scribe = {
        type = "app";
        program = pkgs.lib.getExe' packages.default "nix-scribe";
        meta.description = "Generate a declarative NixOS configuration from an existing Linux system";
      };
      apps.default = apps.nix-scribe;

      checks.nix-scribe = packages.nix-scribe;
    };
}
