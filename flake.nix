{
  description = "Local LaTeX environment for paper builds";

  inputs.nixpkgs.url = "https://flakehub.com/f/DeterminateSystems/nixpkgs-weekly/0.1";

  outputs = { nixpkgs, ... }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "x86_64-darwin"
        "aarch64-darwin"
      ];
      forAllSystems = nixpkgs.lib.genAttrs systems;
    in
    {
      devShells = forAllSystems (system:
        let
          pkgs = import nixpkgs { inherit system; };
          tex = pkgs.texliveMedium.withPackages (ps: with ps; [
            collection-latexextra
            collection-fontsextra
            collection-fontsrecommended
            collection-bibtexextra
            collection-pictures
            collection-publishers
            collection-xetex
            collection-luatex
          ]);
        in
        {
          default = pkgs.mkShell {
            packages = [
              tex
              pkgs.python3
              pkgs.python3Packages.pygments
              pkgs.inkscape
            ];
          };
        });
    };
}
