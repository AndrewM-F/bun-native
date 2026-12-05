//! Exercises both public initialization orders against the actual macOS input source.
#[cfg(target_os = "macos")]
fn main() {
    use std::rc::Rc;

    let layout_first = gpui_platform::current_platform(false);
    let layout = layout_first.keyboard_layout();
    let first_mapper = layout_first.keyboard_mapper();
    assert!(Rc::ptr_eq(&first_mapper, &layout_first.keyboard_mapper()));

    let mapper_first = gpui_platform::current_platform(false);
    let second_mapper = mapper_first.keyboard_mapper();
    let second_layout = mapper_first.keyboard_layout();
    assert!(Rc::ptr_eq(&second_mapper, &mapper_first.keyboard_mapper()));
    assert_eq!(layout.id(), second_layout.id());
    assert_eq!(layout.name(), second_layout.name());
    assert_eq!(
        first_mapper.get_key_equivalents(),
        second_mapper.get_key_equivalents()
    );
}

#[cfg(not(target_os = "macos"))]
fn main() {}
