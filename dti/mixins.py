class Object:
    __slots__ = ()
    id: int | str

    def __eq__(self, other: object) -> bool:
        return isinstance(other, self.__class__) and other.id == self.id

    def __hash__(self) -> int:
        return hash(str(self.__class__) + str(self.id))
