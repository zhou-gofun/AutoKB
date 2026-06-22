from autokb.pipeline.graph import compile_graph
g = compile_graph()
ch = g.channels
for key in ['descriptions', 'strategies', 'errors', 'images', 'processed_images']:
    print(f"  {key}: {type(ch[key]).__name__}")
