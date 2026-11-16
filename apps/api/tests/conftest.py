"""Having a conftest here puts tests/ on sys.path, so shared helpers such as retrieval_doubles
import the same way in every test directory and in the worker's spawned analysis process."""
