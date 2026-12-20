/* Mode 14 renderer: copy the 8-slot custom palette (g_rgb_palette 0x794C, R,G,B per slot) into the
   frame (g_rgb_frame 0x7964). Called from the ISR effect switch stub only when the mode is 14. */
typedef unsigned char u8;
void mode14_render(void)
{
    volatile u8 *pal = (volatile u8 *)0x794C;
    volatile u8 *frame = (volatile u8 *)0x7964;
    for (int i = 0; i < 24; i++)
        frame[i] = pal[i];
}
