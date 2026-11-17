// Native rendering of the original Orbit favicon's vector geometry. No external tools/fonts.
import AppKit
import Foundation
let output = URL(fileURLWithPath: CommandLine.arguments.dropFirst().first ?? "shared/design/Orbit.iconset")
try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true)
for (name, pixels) in [("icon_16x16",16),("icon_16x16@2x",32),("icon_32x32",32),("icon_32x32@2x",64),("icon_128x128",128),("icon_128x128@2x",256),("icon_256x256",256),("icon_256x256@2x",512),("icon_512x512",512),("icon_512x512@2x",1024)] {
    let side = CGFloat(pixels)
    guard let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0), let context = NSGraphicsContext(bitmapImageRep: bitmap) else { fatalError("Could not render icon") }
    NSGraphicsContext.saveGraphicsState(); NSGraphicsContext.current = context
    NSColor(red:4/255,green:7/255,blue:12/255,alpha:1).setFill()
    NSBezierPath(roundedRect: CGRect(x:0,y:0,width:side,height:side),xRadius:side*0.2,yRadius:side*0.2).fill()
    let cyan=NSColor(red:95/255,green:220/255,blue:1,alpha:1)
    cyan.setFill(); NSBezierPath(ovalIn:CGRect(x:side*0.421,y:side*0.421,width:side*0.158,height:side*0.158)).fill()
    let transform=NSAffineTransform(); transform.translateX(by:side/2,yBy:side/2);transform.rotate(byDegrees:28);transform.concat()
    let orbit=NSBezierPath(ovalIn:CGRect(x:-side*0.229,y:-side*0.105,width:side*0.458,height:side*0.21));orbit.lineWidth=max(1,side*0.025);cyan.setStroke();orbit.stroke()
    NSColor(red:1,green:180/255,blue:84/255,alpha:1).setFill()
    NSBezierPath(ovalIn:CGRect(x:side*0.162,y:-side*0.035,width:side*0.07,height:side*0.07)).fill()
    NSGraphicsContext.restoreGraphicsState()
    guard let data=bitmap.representation(using:.png,properties:[:]) else { fatalError("Could not save icon") }
    try data.write(to: output.appendingPathComponent(name+".png"))
}
