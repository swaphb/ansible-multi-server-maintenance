{
  description = "Multi-distro Ansible Core server maintenance development shell";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixpkgs-unstable";
  };

  outputs =
    { self, nixpkgs }:
    let
      supportedSystems = [
        "x86_64-linux"
        "aarch64-linux"
        "aarch64-darwin"
      ];
      forAllSystems =
        f:
        nixpkgs.lib.genAttrs supportedSystems (
          system:
          f {
            inherit system;
            pkgs = import nixpkgs { inherit system; };
          }
        );
    in
    {
      devShells = forAllSystems (
        { pkgs, ... }:
        let
          pythonEnv = pkgs.python3.withPackages (ps: [
            ps.pyyaml
            ps.jinja2
          ]);
        in
        {
          default = pkgs.mkShell {
            name = "ansible-server-maintenance";
            packages = [
              pkgs.ansible
              pkgs.ansible-lint
              pkgs.yamllint
              pythonEnv
              pkgs.gitleaks
              pkgs.gnumake
            ];
          };
        }
      );

      checks = forAllSystems (
        { pkgs, ... }:
        let
          pythonEnv = pkgs.python3.withPackages (ps: [
            ps.pyyaml
            ps.jinja2
          ]);
        in
        {
          devshell-tools =
            pkgs.runCommand "check-devshell-tools"
              {
                nativeBuildInputs = [
                  pkgs.ansible
                  pkgs.ansible-lint
                  pkgs.yamllint
                  pythonEnv
                  pkgs.gitleaks
                  pkgs.gnumake
                ];
              }
              ''
                ansible --version > /dev/null
                ansible-lint --version > /dev/null
                yamllint --version > /dev/null
                python3 -c "import yaml, jinja2"
                gitleaks version > /dev/null
                make --version > /dev/null
                touch "$out"
              '';
        }
      );

      formatter = forAllSystems ({ pkgs, ... }: pkgs.nixfmt);
    };
}
