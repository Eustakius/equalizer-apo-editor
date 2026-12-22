fn main() {
    slint_build::compile("ui/app.slint").unwrap();
    // The icon shortcuts and the taskbar show, and the details in Properties.
    let mut resource = winresource::WindowsResource::new();
    resource.set_icon("../docs/ApoEditor.ico");
    resource.set("ProductName", "ApoEditor");
    resource.set("FileDescription", "Configuration Editor for Equalizer APO (Rust)");
    resource.compile().unwrap();
}
