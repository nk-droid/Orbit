// Native rendering of the Orbit logo (frontends/web/public/favicon.svg, checked by scripts/check-logo.py). No external tools or fonts.
//   swift scripts/make-macos-icon.swift && iconutil -c icns shared/design/Orbit.iconset -o shared/design/Orbit.icns
// Also writes OrbitAppIcon.png next to the iconset: the square, opaque 1024 px icon iOS needs (it rounds the corners itself).
import AppKit
import Foundation
let output = URL(fileURLWithPath: CommandLine.arguments.dropFirst().first ?? "shared/design/Orbit.iconset")
try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true)
for (name, pixels) in [("OrbitAppIcon",1024),("icon_16x16",16),("icon_16x16@2x",32),("icon_32x32",32),("icon_32x32@2x",64),("icon_128x128",128),("icon_128x128@2x",256),("icon_256x256",256),("icon_256x256@2x",512),("icon_512x512",512),("icon_512x512@2x",1024)] {
    let side = CGFloat(pixels), square = name == "OrbitAppIcon", unit = side * 9 / 512
    guard let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels, bitsPerSample: 8, samplesPerPixel: square ? 3 : 4, hasAlpha: !square, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: square ? 32 : 0), let context = NSGraphicsContext(bitmapImageRep: bitmap) else { fatalError("Could not render icon") }
    NSGraphicsContext.saveGraphicsState(); NSGraphicsContext.current = context
    NSColor(red:4/255,green:7/255,blue:12/255,alpha:1).setFill()
    NSBezierPath(roundedRect: CGRect(x:0,y:0,width:side,height:side),xRadius:square ? 0 : side*0.2,yRadius:square ? 0 : side*0.2).fill()
    let cyan=NSColor(red:95/255,green:220/255,blue:1,alpha:1)
    // Logo units: 32 per mark, centred; AppKit's y axis points up.
    let transform=NSAffineTransform(); transform.translateX(by:side/2,yBy:side/2); transform.scale(by:unit); transform.concat()
    cyan.setFill(); NSBezierPath(ovalIn:CGRect(x:-4.5,y:-4.5,width:9,height:9)).fill()
    NSColor(red:1,green:180/255,blue:84/255,alpha:1).setFill()
    let satellite=NSBezierPath(ovalIn:CGRect(x:9.5,y:4.1,width:4,height:4))
    let tilt=NSAffineTransform(); tilt.rotate(byDegrees:28)
    let orbit=NSBezierPath(ovalIn:CGRect(x:-13,y:-6,width:26,height:12)); orbit.transform(using:tilt as AffineTransform); orbit.lineWidth=max(1/unit,1.4); cyan.setStroke(); orbit.stroke()
    satellite.fill()
    NSGraphicsContext.restoreGraphicsState()
    guard let data=bitmap.representation(using:.png,properties:[:]) else { fatalError("Could not save icon") }
    try data.write(to: (square ? output.deletingLastPathComponent() : output).appendingPathComponent(name+".png"))
}
