#!/usr/bin/env python3
"""pack.py [OUTPUT.vsix]: packs this extension, with only Python's standard library. The same files give the same bytes.

A .vsix is a zip file with the extension in extension/, a list of content types and a manifest. The official tool for this is
`npx @vscode/vsce package`, which works on this folder too.
"""

import json
import os
import sys
import zipfile
from xml.sax.saxutils import escape, quoteattr

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = ["package.json", "extension.js", "client.js", "README.md", "LICENSE", "NOTICE", "language-rattle.json", "language-antt.json",
         "language-conf.json", "syntaxes/rattle.tmLanguage.json", "syntaxes/antt.tmLanguage.json", "snippets/rattle.json",
         "snippets/antt.json", "snippets/symbols.json"]
TYPES = {"json": "application/json", "js": "application/javascript", "md": "text/markdown", "txt": "text/plain",
         "vsixmanifest": "text/xml"}


def manifest(package):
    properties = {
        "Microsoft.VisualStudio.Code.Engine": package["engines"]["vscode"],
        "Microsoft.VisualStudio.Code.ExtensionDependencies": "",
        "Microsoft.VisualStudio.Code.ExtensionPack": "",
        "Microsoft.VisualStudio.Code.ExtensionKind": ",".join(package["extensionKind"]),
        "Microsoft.VisualStudio.Code.LocalizedLanguages": "",
        "Microsoft.VisualStudio.Code.ExecutesCode": "true",
        "Microsoft.VisualStudio.Services.Links.Source": package["repository"]["url"],
        "Microsoft.VisualStudio.Services.GitHubFlavoredMarkdown": "true",
    }
    return """<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id=%s Version=%s Publisher=%s />
    <DisplayName>%s</DisplayName>
    <Description xml:space="preserve">%s</Description>
    <Tags>%s</Tags>
    <Categories>%s</Categories>
    <GalleryFlags>Public Preview</GalleryFlags>
    <Properties>
%s
    </Properties>
    <License>extension/LICENSE.txt</License>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code"/>
  </Installation>
  <Dependencies/>
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true" />
    <Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/readme.md" Addressable="true" />
    <Asset Type="Microsoft.VisualStudio.Services.Content.License" Path="extension/LICENSE.txt" Addressable="true" />
  </Assets>
</PackageManifest>
""" % (quoteattr(package["name"]), quoteattr(package["version"]), quoteattr(package["publisher"]), escape(package["displayName"]),
       escape(package["description"]), escape(",".join(package["keywords"])), escape(",".join(package["categories"])),
       "\n".join("      <Property Id=%s Value=%s />" % (quoteattr(name), quoteattr(value)) for name, value in properties.items()))


def main():
    with open(os.path.join(HERE, "package.json"), encoding="utf-8") as file:
        package = json.load(file)
    output = sys.argv[1] if len(sys.argv) > 1 else "%s-%s.vsix" % (package["name"], package["version"])
    types = "".join('<Default Extension=".%s" ContentType="%s"/>' % it for it in sorted(TYPES.items()))
    parts = [("extension.vsixmanifest", manifest(package)),
             ("[Content_Types].xml", '<?xml version="1.0" encoding="utf-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
                                     'content-types">%s<Override PartName="/extension/NOTICE" ContentType="text/plain"/></Types>\n' % types)]
    for name in FILES:
        with open(os.path.join(HERE, name), encoding="utf-8") as file:
            # vsce writes these two names so, and the manifest above names them.
            parts.append(("extension/" + {"README.md": "readme.md", "LICENSE": "LICENSE.txt"}.get(name, name), file.read()))
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in parts:
            about = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            about.compress_type = zipfile.ZIP_DEFLATED
            about.external_attr = 0o644 << 16
            archive.writestr(about, text)
    print("Wrote %s (%d files). Install it with: code --install-extension %s" % (output, len(parts), output))


if __name__ == "__main__":
    main()
