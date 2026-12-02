.section .text.heap_shim,"ax"
.global heap_shim
heap_shim:
 mr 6,28
 b create_scene_heap
