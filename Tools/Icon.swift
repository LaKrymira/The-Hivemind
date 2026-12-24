import AppKit

// Reads only the in-project pixel palette and sprite rows from Tools/icon.sh.
struct Sprite: Decodable { let rows: [String]; let colors: [String:String] }
let sprite = try JSONDecoder().decode(Sprite.self, from: FileHandle.standardInput.readDataToEndOfFile())
let palette: [String: CGColor] = sprite.colors.mapValues { hex in
    let v = Int(hex.dropFirst(), radix:16)!
    return CGColor(red: CGFloat((v >> 16) & 255)/255, green: CGFloat((v >> 8) & 255)/255, blue: CGFloat(v & 255)/255, alpha:1)
}
let dir=URL(fileURLWithPath:"build/SwarmStudio.iconset")
try FileManager.default.createDirectory(at:dir,withIntermediateDirectories:true)
for base in [16,32,128,256,512] {
    for scale in [1,2] {
        let n=base*scale
        let rep=NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:n,pixelsHigh:n,bitsPerSample:8,samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,bytesPerRow:0,bitsPerPixel:0)!
        let graphics=NSGraphicsContext(bitmapImageRep:rep)!
        let cg=graphics.cgContext
        cg.scaleBy(x:CGFloat(n)/1024.0,y:CGFloat(n)/1024.0)
        let square=CGPath(roundedRect:CGRect(x:99,y:99,width:826,height:826),cornerWidth:195,cornerHeight:195,transform:nil)
        cg.saveGState()
        cg.setShadow(offset:CGSize(width:0,height:-15),blur:28,color:CGColor(red:0.20,green:0.13,blue:0.17,alpha:0.25))
        cg.setFillColor(CGColor(red:1,green:0.6,blue:0.1,alpha:1))
        cg.addPath(square);cg.fillPath()
        cg.restoreGState()
        cg.saveGState()
        cg.addPath(square);cg.clip()
        let gradient=CGGradient(colorsSpace:CGColorSpaceCreateDeviceRGB(),colors:[CGColor(red:0.32,green:0.25,blue:0.4,alpha:1),CGColor(red:0.17,green:0.14,blue:0.22,alpha:1),CGColor(red:0.11,green:0.09,blue:0.14,alpha:1)] as CFArray,locations:[0,0.58,1])!
        cg.drawLinearGradient(gradient,start:CGPoint(x:330,y:925),end:CGPoint(x:640,y:99),options:[.drawsBeforeStartLocation,.drawsAfterEndLocation])
        cg.restoreGState()
        cg.addPath(square);cg.setLineWidth(6);cg.setStrokeColor(CGColor(gray:1,alpha:0.4));cg.strokePath()
        let step: CGFloat = 19
        cg.setShouldAntialias(n<48)
        cg.beginTransparencyLayer(auxiliaryInfo: nil)
        for (row, pixels) in sprite.rows.enumerated() {
            for (col, c) in pixels.enumerated() {
                guard let color = palette[String(c)] else {continue}
                cg.setFillColor(color)
                cg.fill(CGRect(x:114+CGFloat(col)*step,y:493+CGFloat(17-row)*step,width:step+0.025,height:step+0.025))
            }
        }
        cg.endTransparencyLayer()
        let file=dir.appendingPathComponent("icon_\(base)x\(base)\(scale==1 ? "" : "@2x").png")
        try rep.representation(using:.png,properties:[:])!.write(to:file)
    }
}
