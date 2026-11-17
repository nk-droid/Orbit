import AppKit
let image=NSImage(size:NSSize(width:900,height:600))
image.lockFocus()
NSColor.white.setFill();NSRect(x:0,y:0,width:900,height:600).fill()
let attrs:[NSAttributedString.Key:Any]=[.font:NSFont.systemFont(ofSize:42),.foregroundColor:NSColor.black]
("ORBIT LOCAL TEST\nStatus: READY\nTotal: 42\n\nThis is a synthetic test image." as NSString).draw(in:NSRect(x:55,y:90,width:800,height:450),withAttributes:attrs)
image.unlockFocus()
let data=NSBitmapImageRep(data:image.tiffRepresentation!)!.representation(using:.png,properties:[:])!
try data.write(to:URL(fileURLWithPath:CommandLine.arguments[1]))
print("Created a synthetic image; no screen capture was used.")
