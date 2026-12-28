-- Cómo trata Hyprland a la ventana de Lena: suelta, encima de las demás, sin adornos y sin quitarte el teclado.
hl.window_rule({
    name = "lena",
    match = { class = "^lena$", title = "^Lena$" },
    float = true,
    pin = true,
    no_initial_focus = true,
    no_follow_mouse = true,
    no_anim = true,
    no_blur = true,
    no_shadow = true,
    no_glow = true,
    no_dim = true,
    border_size = 0,
    rounding = 0,
    opacity = "1 override 1 override 1 override",
})
