# 自定义绘制

## 自定义绘制要点

* 重写基类选择
* 重写方法生命周期，调用时序
* 如何触发重新渲染
* 性能-顶点组织（cpu）&& 顶点数据提交 && 重绘
* 绘制方法


## 重写基类选择

自定义绘制UI需要重写的基类是--> **UUserWidget**

示例代码:
```C++

UCLASS(BlueprintType,Blueprintable)//??
//      ??
class Proj_API XXWidget:public UUserWidget {
    // ??
    GENERATED_BODY()

}


```



## 重写方法&&重写方法的生命周期&&调用时序

## 重新渲染如何重新触发

## 性能&&顶点组织&&顶点数据提交&&重绘

## 绘制方法&&绘制数学结构