

## 鼠标进入和离开UI区域

使用的基类是- **UUserWidget**

其中有两个方法

```C++
UFUNCTION(BlueprintImplementableEvent, Category="Mouse")
void OnMouseEnter(FGeometry MyGeometry, FPointerEvent MouseEvent);

UFUNCTION(BlueprintImplementableEvent, Category="Mouse")
void OnMouseLeave(FPointerEvent MouseEvent);
```
分别表示鼠标进入和鼠标离开


```
FSlateApplication（全局鼠标路由）
  → 重新做 hit test，得到 hovered path（从 SWindow 到最末端的控件链）
  → 与上一帧的路径对比
      ├─ 旧路径里有、新路径里没有的控件 → OnMouseLeave（从叶子往根冒泡）
      └─ 新路径里新增的控件           → OnMouseEnter（从根往叶子）
  → SWidget::OnMouseEnter / OnMouseLeave（虚函数，默认向父级路由）
  → SObjectWidget::OnMouseEnter / OnMouseLeave
  → UUserWidget::NativeOnMouseEnter / NativeOnMouseLeave
  → UUserWidget::OnMouseEnter / OnMouseLeave（BlueprintImplementableEvent）
  → UnLua 覆写的 Lua 函数
```

关键在于全局路由路径和上一帧的变更差异。

对于**UnLua**来说标记为 **UFUNCTION(BlueprintImplementableEvent** 直接用同名覆写就好


重点是 HitTest 的全局路由路径变更就会触发 OnMouseLeave 有以下几个类型。
> * 鼠标移动到别的控件上   < --- **这次踩坑就是鼠标移动到特效的UI上了，而并不是熔炉的框上**
> * 有控件被显示 / 隐藏 / SetVisibility 变化（比如上面盖了一层）
> * 控件被 RemoveFromParent、ListView 重建条目
> * 控件几何变化（动画、布局重排、SetRenderTransform）
> * 窗口失焦 / 输入模式切换（SetInputMode）

还有个小贴士 ui 必须参与HitTest,所以可视选项类型需要确保正确。


## DebugGetWidgetPathUnderCursor

查询鼠标点击的控件路径方法

```C++

FString UGDCObjectLibrary::DebugGetWidgetPathUnderCursor(bool bVerbose)
{
	FSlateApplication& SlateApp = FSlateApplication::Get();
	const FVector2D CursorPos = SlateApp.GetCursorPos();

	// 与 Slate 事件路由完全一致的命中测试：返回鼠标下实际会被路由事件的 WidgetPath。
	// bIgnoreEnabledStatus=false → 与真实事件命中一致（disabled 控件不参与命中）。
	FWidgetPath WidgetPath = SlateApp.LocateWindowUnderMouse(
		CursorPos,
		SlateApp.GetInteractiveTopLevelWindows(),
		false,
		0);

	TArray<FString> Parts;
	for (int32 i = 0; i < WidgetPath.Widgets.Num(); ++i)
	{
		const FArrangedWidget& Arranged = WidgetPath.Widgets[i];
		const FString TypeName = Arranged.Widget->GetTypeAsString();

		// 对 SObjectWidget（UUserWidget 的 Slate 节点）追加 UUserWidget 类名，
		// 便于直接从命中链识别穿透点击命中的到底是哪个界面（MainPage/SubWindow 等）。
		// 注意：TSharedRef::Get() 返回引用，需先取地址再向下转型为 const SObjectWidget*。
		if (TypeName == TEXT("SObjectWidget"))
		{
			const SWidget& WidgetRef = Arranged.Widget.Get();
			if (const SObjectWidget* ObjWidget = static_cast<const SObjectWidget*>(&WidgetRef))
			{
				if (const UUserWidget* UW = ObjWidget->GetWidgetObject())
				{
					Parts.Add(TypeName + TEXT("(") + UW->GetClass()->GetName() + TEXT(")"));
					continue;
				}
			}
		}
		Parts.Add(TypeName);
	}

	const FString PathStr = FString::Join(Parts, TEXT(" > "));

	if (bVerbose)
	{
		UE_LOG(LogTemp, Log, TEXT("[UIDebug] Cursor=(%.0f,%.0f) bHitUI=%d WidgetPath=%s"),
			CursorPos.X, CursorPos.Y, WidgetPath.IsValid() ? 1 : 0, *PathStr);
	}

	return PathStr;
}

```