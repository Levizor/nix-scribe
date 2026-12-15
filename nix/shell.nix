{ inputs, ... }:
{
  perSystem =
    {
      config,
      pkgs,
      pythonSet,
      workspace,
      ...
    }:
    let
      editableOverlay = workspace.mkEditablePyprojectOverlay {
        root = "$REPO_ROOT";
      };

      editablePythonSet = pythonSet.overrideScope editableOverlay;
      virtualenv = editablePythonSet.mkVirtualEnv "nix-scribe-dev-env" workspace.deps.all;
      nixScribeGen = pkgs.writeShellScriptBin "nix-scribe-gen" ''
        exec ${virtualenv}/bin/python -m nix_scribe.tools.gen "$@"
      '';
      nixScribeProbe = pkgs.writeShellScriptBin "nix-scribe-probe" ''
        exec ${virtualenv}/bin/python -m nix_scribe.tools.probe "$@"
      '';
      nixScribeEval = pkgs.writeShellScriptBin "nix-scribe-eval" ''
        exec ${virtualenv}/bin/python -m nix_scribe.tools.eval "$@"
      '';
      nixScribeDefaults = pkgs.writeShellScriptBin "nix-scribe-defaults" ''
        exec ${virtualenv}/bin/python -m nix_scribe.tools.defaults "$@"
      '';
    in
    {
      devShells.default = pkgs.mkShell {
        packages = with pkgs; [
          virtualenv
          nixScribeGen
          nixScribeProbe
          nixScribeEval
          nixScribeDefaults
          zstd
          uv
          act
          nixfmt-rfc-style
          pre-commit
        ];

        env = {
          UV_NO_SYNC = "1";
          UV_PYTHON = pythonSet.python.interpreter;
          UV_PYTHON_DOWNLOADS = "never";
          NIX_SCRIBE_NIXPKGS_PATH = "${inputs.nixpkgs}";
        };

        shellHook = ''
          unset PYTHONPATH
          export REPO_ROOT=$(git rev-parse --show-toplevel)
          if [ -d .git ]; then
            pre-commit install > /dev/null
            echo "Pre-commit hooks installed 🪝"
          fi
          echo "Shell Ready ✅"
        '';
      };
    };
}
